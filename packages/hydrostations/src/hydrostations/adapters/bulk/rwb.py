"""Rwanda Water Resources Board (RWB) water portal adapter.

RWB's water portal (waterportal.rwb.rw) is a Drupal site whose two
real-time dashboard pages -- `/data/real_time_data` (Q, "surface
water") and `/data/realtime_ground_water` (GW) -- each server-render
one radio-button `<input>` per station, confirmed live: the button's
`value` is the station's AQUARIUS Time-Series identifier
(`{Parameter}.{Label}@{Identifier}@{UniqueId}`), e.g.
`HG.Telemetry@SW29@246ad77e16cf44d6a95ddd277a8bcf4d`. There is no
separate catalogue/station-list endpoint -- these two pages are the
only place the full station set is enumerated.

The page's own jQuery calls a Drupal AJAX proxy,
`/getDataTimeSerieAjaxNg/{series_id}` (POST, no auth), confirmed live
to return real station metadata (`Latitude`/`Longitude`/`LocationName`/
`LocationType`/`Elevation`, plus a `STARTDATE` extended attribute used
here as `first_obs`) *and* its most recent readings in the same call --
one request per station resolves everything, no second per-station
detail fetch needed (lighter than Nepal's DHM, which needs two).

39 Q + 25 GW stations confirmed live (one GW station, confirmed live,
consistently 500s -- skipped, same reasoning as any other per-station
fetch failure). One other GW station carries `Latitude`/`Longitude`
`0, 0` -- nowhere near Rwanda, confirmed live to be a null-island
placeholder rather than a real fix -- skipped the same as an outright
null coordinate, not geocoded. ~30 of the remaining stations have no
reading in the window this endpoint returns (confirmed live, not a
parsing bug -- same "real stations can be offline" precedent as DMH
Paraguay's `tiene_datos: "no"` rows); `last_obs` is left null for
these rather than guessed at.

`LocationType` (`"Hydrology Station"`/`"Surfacewater Station"` on the Q
page, `"Groundwater Station"`/`"Water Quality Site"` on the GW page --
confirmed live to not map cleanly to compartment on its own) is kept as
`variables`, but compartment assignment itself comes from which of the
two pages a station's id was scraped from, same reasoning as every
other adapter that trusts its own page/endpoint structure over an
inconsistent native type field.

No explicit license statement found on either rwb.rw or the water
portal itself; treated as open government data, citation to RWB
requested, same precedent as DGA/INA/DMH/INSIVUMEH/DHM.
"""

from __future__ import annotations

import re

import geopandas as gpd
import httpx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.base import BulkFileAdapter
from hydrostations.schema import parse_timestamp, stations_frame_from_records

_SERIES_ID_RE = re.compile(r'name="radio"[^>]*value="([^"]+)"')


class RwbAdapter(BulkFileAdapter):
    protocol = "rwb_waterportal"

    def fetch_stations(
        self,
        *,
        bbox: BBox | None = None,
        compartment: str | None = None,
    ) -> gpd.GeoDataFrame:
        by_compartment = self.entry.rwb.station_list_url_by_compartment
        if compartment is not None:
            if compartment not in by_compartment:
                return stations_frame_from_records([])
            compartments = [compartment]
        else:
            compartments = list(by_compartment)

        records = []
        with httpx.Client(timeout=30.0) as client:
            for comp in compartments:
                for series_id in self._fetch_series_ids(client, by_compartment[comp]):
                    detail = self._fetch_detail(client, series_id)
                    if detail is None:
                        continue
                    info = detail.get("info") or {}
                    lat, lon = info.get("Latitude"), info.get("Longitude")
                    # Confirmed live: one GW station (F55) carries
                    # Latitude/Longitude 0, 0 -- nowhere near Rwanda, a
                    # null-island placeholder rather than a real fix --
                    # skipped same as an outright null, not geocoded.
                    if lat is None or lon is None or (lat == 0 and lon == 0):
                        continue
                    records.append(self._to_record(comp, series_id, info, detail.get("data1")))

        frame = stations_frame_from_records(records)
        return self._filter_by_bbox(frame, bbox)

    def _fetch_series_ids(self, client: httpx.Client, list_url: str) -> list[str]:
        response = client.get(list_url)
        response.raise_for_status()
        return sorted(set(_SERIES_ID_RE.findall(response.text)))

    def _fetch_detail(self, client: httpx.Client, series_id: str) -> dict | None:
        url = self.entry.rwb.detail_url_template.format(series_id=series_id)
        try:
            response = client.post(url, headers={"X-Requested-With": "XMLHttpRequest"})
            response.raise_for_status()
        except httpx.HTTPError:
            return None
        try:
            return response.json()
        except ValueError:
            return None

    def _to_record(
        self, compartment: str, series_id: str, info: dict, readings: list[dict] | None
    ) -> dict:
        latest = readings[0] if readings else None
        start_date = next(
            (
                attr.get("Value")
                for attr in info.get("ExtendedAttributes", [])
                if attr.get("Name") == "STARTDATE"
            ),
            None,
        )
        location_type = info.get("LocationType")
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": info.get("Identifier") or series_id,
            "name": info.get("LocationName"),
            "lon": info["Longitude"],
            "lat": info["Latitude"],
            "compartment": compartment,
            "variables": [location_type] if location_type else [],
            "elevation_m": info.get("Elevation"),
            "first_obs": parse_timestamp(start_date) if start_date else None,
            "last_obs": parse_timestamp(latest["date"]) if latest else None,
            "wsi": None,
            "license": self.license,
            "redistribution_ok": self.redistribution_ok,
            "raw": {"series_id": series_id, "location_type": location_type},
        }
