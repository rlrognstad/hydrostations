"""Nile Basin Initiative (NBI) regional hydrological monitoring network.

NBI is an intergovernmental partnership of 10 Nile Basin countries
(Burundi, DR Congo, Egypt, Ethiopia, Kenya, Rwanda, South Sudan, The
Sudan, Tanzania, Uganda -- Eritrea an observer). Its "Regional
Hydrological Monitoring System" page (nilebasin.org/hydromet/map)
server-renders the *entire* station set directly into the page's own
HTML as a literal `var markers = [...]` JSON array -- confirmed live,
no auth, no per-station request needed at all, lighter than every
other embedded-JSON source in this register (DHM Nepal needs one
request per station to resolve coordinates; this page carries all of
them already).

74 real stations confirmed live across 9 of the 10 member countries
(Burundi, DRC, Ethiopia, Kenya, Rwanda, South Sudan, Sudan, Tanzania,
Uganda), no nulls, no duplicate `regional_id`s. Each marker's own `url`
field points to a login-gated DataSight Cloud portal
(dsweb.datasight.cloud) for the actual time-series values -- not
reachable without an account, so `first_obs`/`last_obs` stay null here;
only the catalogue itself (name/coordinates/sensor type/station type/
sub-basin/water body) is public.

`station_type` is `"River Stage"` (Q), `"Lake Level"` (SW), or null for
13 Ethiopian stations (confirmed live -- these are still real river
gauges by name, just missing this one field) -- null is treated as Q,
same reasoning as every other adapter that falls back sensibly on a
native field with real but incomplete coverage.

No explicit data-license statement found; nilebasin.org's footer
carries a generic "All rights reserved" site copyright notice, not a
data-specific one. Treated as open given the station map itself is
public with no auth, citation to NBI requested, same precedent as
DGA/INA/DMH/INSIVUMEH/DHM/RWB.
"""

from __future__ import annotations

import json
import re

import geopandas as gpd
import httpx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.base import BulkFileAdapter
from hydrostations.schema import stations_frame_from_records

_MARKERS_RE = re.compile(r"var markers = (\[.*?\]);", re.DOTALL)

_COMPARTMENT_BY_STATION_TYPE = {
    "River Stage": "Q",
    "Lake Level": "SW",
}


class NbiAdapter(BulkFileAdapter):
    protocol = "nbi_hydromet_markers"

    def fetch_stations(
        self,
        *,
        bbox: BBox | None = None,
        compartment: str | None = None,
    ) -> gpd.GeoDataFrame:
        if compartment is not None and compartment not in self.compartments:
            return stations_frame_from_records([])

        response = httpx.get(self.entry.nbi.page_url, timeout=30.0)
        response.raise_for_status()
        match = _MARKERS_RE.search(response.text)
        markers = json.loads(match.group(1)) if match else []

        records = []
        for marker in markers:
            comp = _COMPARTMENT_BY_STATION_TYPE.get(marker.get("station_type"), "Q")
            if compartment is not None and comp != compartment:
                continue
            records.append(self._to_record(marker, comp))

        frame = stations_frame_from_records(records)
        return self._filter_by_bbox(frame, bbox)

    def _to_record(self, marker: dict, compartment: str) -> dict:
        sensor_type = marker.get("sensor_type")
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": marker["regional_id"],
            "name": marker.get("name"),
            "lon": float(marker["longitude"]),
            "lat": float(marker["latitude"]),
            "compartment": compartment,
            "variables": [sensor_type] if sensor_type else [],
            "elevation_m": None,
            "first_obs": None,
            "last_obs": None,
            "wsi": None,
            "license": self.license,
            "redistribution_ok": self.redistribution_ok,
            "raw": {
                "country": marker.get("country"),
                "station_type": marker.get("station_type"),
                "sub_basin": marker.get("sub_basin"),
                "water_body": marker.get("water_body"),
                "significance": marker.get("significance"),
            },
        }
