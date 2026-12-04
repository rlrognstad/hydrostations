"""OPW waterlevel.ie (Ireland hydrometric network) adapter.

Office of Public Works real-time water-level network -- confirmed live,
documented at waterlevel.ie/page/api/. Two pre-generated, anonymous
endpoints:

* `geojson/` -- the real station catalogue: `ref` (5-digit station
  number) and `name` per station, Point geometry. 468 stations confirmed
  live, lat/lon always present, no duplicates.
* `geojson/latest/` -- the latest reading per *sensor* (level, OD-datum
  level, temperature, battery voltage, ... -- sensor numbering is
  per-station, not a fixed global code), several rows per station_ref.
  No period-of-record here, just "the most recent reading" -- used only
  to derive `last_obs` (max datetime across a station's sensors) and the
  sensor-code list for `variables`; `first_obs` is left null.

Neither endpoint takes a bbox or any query parameter (both are
pre-generated files, confirmed live) -- fetched in full and filtered
client-side via `BulkFileAdapter._filter_by_bbox()`.

The whole network measures water level -- Q only, no separate rainfall
stations.

Per the API terms page, only station refs in `opw.redistribution_ref_max`
(default 1-41000, documented by OPW itself) are cleared for
republication; 4 real stations outside that range (internal/third-party
gauges: Headford OPW 83001, Listowel Bridge 93002, Crossmolina Temp
94119, Ovens Bridge RB 99103, confirmed live) get `redistribution_ok:
False` per-record rather than the entry's default `True`.
"""

from __future__ import annotations

import geopandas as gpd
import httpx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.base import BulkFileAdapter
from hydrostations.schema import parse_timestamp, stations_frame_from_records


class OpwAdapter(BulkFileAdapter):
    protocol = "opw_waterlevel"

    def fetch_stations(
        self,
        *,
        bbox: BBox | None = None,
        compartment: str | None = None,
    ) -> gpd.GeoDataFrame:
        if compartment is not None and compartment not in self.compartments:
            return stations_frame_from_records([])

        stations = self._fetch_stations()
        latest = self._fetch_latest()
        records = [self._to_record(s, latest.get(s["ref"])) for s in stations]
        frame = stations_frame_from_records(records)
        return self._filter_by_bbox(frame, bbox)

    def _fetch_stations(self) -> list[dict]:
        response = httpx.get(f"{self.entry.endpoint}/geojson/", timeout=30.0)
        response.raise_for_status()
        stations = []
        for feature in response.json().get("features", []):
            props = feature["properties"]
            lon, lat = feature["geometry"]["coordinates"]
            stations.append(
                {"ref": props["ref"], "name": props.get("name"), "lon": lon, "lat": lat}
            )
        return stations

    def _fetch_latest(self) -> dict[str, dict]:
        response = httpx.get(f"{self.entry.endpoint}/geojson/latest/", timeout=30.0)
        response.raise_for_status()
        by_ref: dict[str, dict] = {}
        for feature in response.json().get("features", []):
            props = feature["properties"]
            ref = props.get("station_ref")
            if ref is None:
                continue
            entry = by_ref.setdefault(ref, {"sensors": set(), "last_obs": None})
            sensor = props.get("sensor_ref")
            if sensor:
                entry["sensors"].add(sensor)
            observed = props.get("datetime")
            if observed and (entry["last_obs"] is None or observed > entry["last_obs"]):
                entry["last_obs"] = observed
        return by_ref

    def _to_record(self, station: dict, latest: dict | None) -> dict:
        ref = station["ref"]
        redistribution_ok = 1 <= int(ref) <= self.entry.opw.redistribution_ref_max
        sensors = sorted(latest["sensors"]) if latest else []
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": ref,
            "name": station.get("name"),
            "lon": station["lon"],
            "lat": station["lat"],
            "compartment": "Q",
            "variables": sensors,
            "first_obs": None,
            "last_obs": parse_timestamp(latest["last_obs"]) if latest else None,
            "wsi": None,
            "license": self.license,
            "redistribution_ok": redistribution_ok,
            "raw": {"ref": ref, "name": station.get("name"), "sensors": sensors},
        }
