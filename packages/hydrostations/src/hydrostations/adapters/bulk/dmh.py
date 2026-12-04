"""Dirección de Meteorología e Hidrología (DMH, Paraguay) adapter.

DMH's main site (meteorologia.gov.py) is a WordPress site whose
river-level pages (`nivel-rio/indexconvencional.php`,
`.../indexautomatica.php`) are server-rendered HTML tables with no
coordinates anywhere on the page or its "ver más" detail page (confirmed
live) -- not usable without geocoding station names ourselves, which
this register deliberately never does. Left unmapped; Q stays without a
Paraguayan source for now.

The automatic weather-station network (EMAS) is a real, clean, no-auth
JSON endpoint instead: `emas/data.json` returns one flat object keyed by
station code, each with real `latitud`/`longitud`, `altura` (elevation),
and the latest observation (confirmed live: 99 stations, no null
coordinates, no duplicate codes). No bbox/query parameter support --
fetched whole and filtered client-side via
`BulkFileAdapter._filter_by_bbox()`, same shape as NRFA/AmeriFlux.

Every EMAS station reports `precipitacion` alongside temperature/
humidity/wind/radiation -- same "meteorological network also counts as a
P source" convention as DGA's Meteorologicas and INA's `tipo IN
('P','M')`. The network itself is a shared feed DMH publishes covering
its own ~83 stations plus a few run by Itaipu Binacional and two
collaborator networks (confirmed live via the `red` field) -- not
filtered out, same reasoning as INA's cross-border Plata Basin stations:
kept simple, left to the coverage bbox.

No explicit license statement found on the serving site (Paraguay's own
open-data portal, datos.gov.py, was down for maintenance when checked);
treated as open government data, citation to DMH requested, same
precedent as DGA/INA.
"""

from __future__ import annotations

import geopandas as gpd
import httpx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.base import BulkFileAdapter
from hydrostations.schema import parse_timestamp, stations_frame_from_records


class DmhAdapter(BulkFileAdapter):
    protocol = "dmh_emas"

    def fetch_stations(
        self,
        *,
        bbox: BBox | None = None,
        compartment: str | None = None,
    ) -> gpd.GeoDataFrame:
        if compartment is not None and compartment not in self.compartments:
            return stations_frame_from_records([])

        response = httpx.get(self.entry.endpoint, timeout=60.0)
        response.raise_for_status()
        estaciones = response.json()["estaciones"]

        records = [self._to_record(codigo, data) for codigo, data in estaciones.items()]
        frame = stations_frame_from_records(records)
        return self._filter_by_bbox(frame, bbox)

    def _to_record(self, codigo: str, data: dict) -> dict:
        meta = data["metadatos"]
        # A handful of stations (confirmed live: `tiene_datos: "no"`) carry
        # `ultima_observacion: null` outright, not just a missing sub-key.
        latest = data.get("ultima_observacion") or {}
        observed = latest.get("fecha", {}).get("utc")
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": codigo,
            "name": meta.get("nombre"),
            "lon": meta["longitud"],
            "lat": meta["latitud"],
            "compartment": "P",
            "variables": ["precipitacion"],
            "elevation_m": meta.get("altura"),
            "first_obs": None,
            "last_obs": parse_timestamp(observed),
            "wsi": None,
            "license": self.license,
            "redistribution_ok": self.redistribution_ok,
            "raw": meta,
        }
