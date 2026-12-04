"""Nepal's Department of Hydrology and Meteorology (DHM) adapter.

DHM's public "River Watch" map (dhm.gov.np/hydrology/river-watch) is a
genuinely real-time Q network, confirmed live, no auth -- but its data
comes from two separate pages, neither a clean single JSON API:

* `dhm_np.table_url` -- a CodeIgniter AJAX endpoint
  (`site/riverWatchTableViewData`), POST with no payload needed: the
  full station list in one call (334 stations confirmed live --
  id/name/basin/district/current waterLevel+datetime/warning level/
  danger level), but with no coordinates at all.
* `dhm_np.detail_url_template` -- each station's own detail page
  (`hydrology/hms-Single/{id}`), confirmed live to carry its
  lat/lon/elevation, but embedded server-side as a `var river =
  '{...}';` JSON blob baked into the page's HTML rather than its own
  AJAX call -- there's no lighter-weight endpoint for just this.

So this fetches the list once, then one detail page per station to
resolve coordinates -- 334 extra requests, confirmed live to take a few
minutes end to end, the slowest source in the register alongside
SIEREM/CoCoRaHS. 20 of the 334 (confirmed live via a full sweep, zero
HTTP/parsing errors) have no resolvable lat/lon on their detail page --
overwhelmingly decommissioned/duplicate/placeholder rows per their own
name or tags ("(duplicate station)", "Non-Op", "RIVER_delete",
"HS_manual" with no RLS/GPS) -- and are skipped, same reasoning as
every other adapter's null-geometry skip.

The real map's marker-layer AJAX endpoint (which does carry
coordinates, confirmed live from the page's own JS) consistently 404s
however it's called -- routing that only resolves inside the SPA's own
request context, not reproducible from a plain request. The per-station
detail page is the one path confirmed to actually work.

Q only -- DHM's rainfall network exists on a separate page
(`hydrology/rainfall-watch-map`) but its own map-data AJAX endpoint
returned an empty result for every no-filter payload tried; left
unbuilt rather than guessed at.

No server-side spatial filter on either endpoint -- fetched whole and
filtered client-side via `BulkFileAdapter._filter_by_bbox()`.
"""

from __future__ import annotations

import json
import re

import geopandas as gpd
import httpx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.base import BulkFileAdapter
from hydrostations.schema import parse_timestamp, stations_frame_from_records

_RIVER_JSON_RE = re.compile(r"var river = '(\{.*?\})';")


class DhmNpAdapter(BulkFileAdapter):
    protocol = "dhm_np_hydrology"

    def fetch_stations(
        self,
        *,
        bbox: BBox | None = None,
        compartment: str | None = None,
    ) -> gpd.GeoDataFrame:
        if compartment is not None and compartment not in self.compartments:
            return stations_frame_from_records([])

        stations = self._fetch_table()
        records = []
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            for station in stations:
                detail = self._fetch_detail(client, station["id"])
                if detail is None:
                    continue
                lat, lon = detail.get("latitude"), detail.get("longitude")
                if lat is None or lon is None:
                    continue
                records.append(self._to_record(station, detail, lon, lat))

        frame = stations_frame_from_records(records)
        return self._filter_by_bbox(frame, bbox)

    def _fetch_table(self) -> list[dict]:
        response = httpx.post(self.entry.dhm_np.table_url, timeout=30.0)
        response.raise_for_status()
        return response.json().get("data", [])

    def _fetch_detail(self, client: httpx.Client, station_id: int) -> dict | None:
        url = self.entry.dhm_np.detail_url_template.format(id=station_id)
        try:
            response = client.get(url)
            response.raise_for_status()
        except httpx.HTTPError:
            return None
        match = _RIVER_JSON_RE.search(response.text)
        if match is None:
            return None
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            return None

    def _to_record(self, station: dict, detail: dict, lon: float, lat: float) -> dict:
        water_level = station.get("waterLevel")
        last_obs = None
        if isinstance(water_level, dict):
            last_obs = parse_timestamp(water_level.get("datetime"))
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": str(station["id"]),
            "name": (station.get("name") or detail.get("name") or "").strip() or None,
            "lon": lon,
            "lat": lat,
            "compartment": "Q",
            "variables": [],
            "elevation_m": detail.get("elevation"),
            "first_obs": None,
            "last_obs": last_obs,
            "wsi": None,
            "license": self.license,
            "redistribution_ok": self.redistribution_ok,
            "raw": {
                "basin": station.get("basin"),
                "district": station.get("district"),
                "warning_level": station.get("warning_level"),
                "danger_level": station.get("danger_level"),
                "description": detail.get("description"),
            },
        }
