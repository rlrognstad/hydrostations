"""Singapore's National Environment Agency (NEA) rainfall network.

Served through data.gov.sg's real-time API gateway
(`api-open.data.gov.sg/v2/real-time/api/rainfall`) -- a clean, no-auth,
CORS-open JSON endpoint, confirmed live: 91 stations in one call, each
with real `location.latitude`/`location.longitude` already attached (no
separate detail-page join needed, unlike Nepal's DHM), plus a single
`readings` entry carrying the latest 5-minute rainfall total per station
and its own timestamp. No bbox/query parameter support -- fetched whole
and filtered client-side via `BulkFileAdapter._filter_by_bbox()`, same
shape as DMH/AmeriFlux/NRFA.

No elevation field anywhere in the response; left null, same as most of
the register's P-only sources.

data.gov.sg publishes under its own Open Data Licence (perpetual,
royalty-free, non-exclusive, attribution requested) -- found directly on
data.gov.sg/open-data-licence, a genuine explicit statement rather than
the "treated as open" fallback used for several other sources in this
register.
"""

from __future__ import annotations

import geopandas as gpd
import httpx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.base import BulkFileAdapter
from hydrostations.schema import parse_timestamp, stations_frame_from_records


class NeaAdapter(BulkFileAdapter):
    protocol = "nea_rainfall"

    def fetch_stations(
        self,
        *,
        bbox: BBox | None = None,
        compartment: str | None = None,
    ) -> gpd.GeoDataFrame:
        if compartment is not None and compartment not in self.compartments:
            return stations_frame_from_records([])

        response = httpx.get(self.entry.endpoint, timeout=30.0)
        response.raise_for_status()
        data = response.json()["data"]

        latest_by_station = self._latest_readings(data.get("readings") or [])
        records = []
        for station in data["stations"]:
            location = station.get("location") or {}
            if location.get("latitude") is None or location.get("longitude") is None:
                continue
            records.append(self._to_record(station, location, latest_by_station))

        frame = stations_frame_from_records(records)
        return self._filter_by_bbox(frame, bbox)

    @staticmethod
    def _latest_readings(readings: list[dict]) -> dict[str, tuple[float | None, str | None]]:
        # Confirmed live: a single timestamp entry per call (this is a
        # "now" snapshot API, not a history query) -- take the last one
        # defensively in case that ever changes.
        if not readings:
            return {}
        latest = readings[-1]
        timestamp = latest.get("timestamp")
        return {
            entry["stationId"]: (entry.get("value"), timestamp) for entry in latest.get("data", [])
        }

    def _to_record(
        self,
        station: dict,
        location: dict,
        latest_by_station: dict[str, tuple[float | None, str | None]],
    ) -> dict:
        value, timestamp = latest_by_station.get(station["id"], (None, None))
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": station["id"],
            "name": station.get("name"),
            "lon": location["longitude"],
            "lat": location["latitude"],
            "compartment": "P",
            "variables": ["rainfall_5min_total"],
            "elevation_m": None,
            "first_obs": None,
            "last_obs": parse_timestamp(timestamp) if timestamp else None,
            "wsi": None,
            "license": self.license,
            "redistribution_ok": self.redistribution_ok,
            "raw": {"deviceId": station.get("deviceId"), "latest_value_mm": value},
        }
