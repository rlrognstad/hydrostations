"""Mexico's CONAGUA / SMN (Servicio Meteorologico Nacional) adapter.

CONAGUA's actual hydrometric/dam network (SINA -- the national water-
information system, sinav30.conagua.gob.mx) is confirmed live but sits
behind a real Incapsula WAF: its GeoServer WFS endpoint and every REST
API found (`PresasPG`, `SINA45`, `SINA46`) 302-redirect to the generic
gob.mx/conagua homepage for any scripted request, cookies or headers
notwithstanding -- only the static frontend (HTML/JS) loads. Confirmed
dead, same class as Taiwan WRA / Thailand's data.go.th earlier in this
register's history. Q (streamflow) and SW (reservoir levels) stay
unmapped for CONAGUA as a result.

SMN -- the National Meteorological Service, itself part of CONAGUA --
runs a separate, non-WAF-protected tool ("SIVEA") with a clean no-auth
JSON API, confirmed live:

* `php/getTodasEstaciones.php` -- the station catalogue: 233 rows, real
  lat/lon/elevation/municipality/state, no null coordinates. Its own
  `fecha_local` field is NOT a trustworthy last-observation timestamp
  -- confirmed live: most rows (including ones with a genuinely live
  reading elsewhere right now) show the same stale date months old,
  so it's used for metadata only here.
* `php/getPrecipitacion.php?per=B30` -- the live reading feed, ~49
  stations, confirmed live with real current timestamps -- joined back
  onto the catalogue by `estacion_m` for a real `last_obs`.

Three station types appear in the catalogue: `EMA`/`ESMA` (land
automatic weather stations, `organismo: SMN`) and `OCEONOGRAFICA`
(marine buoys, `organismo: SEMAR` -- Mexico's Navy, not CONAGUA/SMN at
all) -- the buoys are excluded, same reasoning as every other adapter
that filters a shared catalogue down to the types that actually belong
to its own compartment (INA's unmapped `tipo='V'`, DGA's unmapped
station types). One exact duplicate row (`CABOS`) and one id shared by
two distinct `OCEONOGRAFICA` rows (`L_CARDENAS`, excluded anyway) are
both confirmed live, not a parsing bug -- deduplicated by keeping the
first occurrence.

P only. Every EMA/ESMA station reports precipitation among its other
variables -- same "meteorological network also counts as P" convention
as DGA's Meteorologicas, INA's `tipo IN ('P','M')`, and DMH's EMAS.
"""

from __future__ import annotations

import geopandas as gpd
import httpx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.base import BulkFileAdapter
from hydrostations.schema import parse_timestamp, stations_frame_from_records

_LAND_STATION_TYPES = {"EMA", "ESMA"}


class ConaguaAdapter(BulkFileAdapter):
    protocol = "conagua_sivea"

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

        records = {}
        for station in stations:
            if station.get("tipoestacion") not in _LAND_STATION_TYPES:
                continue
            station_id = station["estacion_m"]
            if station_id in records:
                continue
            records[station_id] = self._to_record(station, latest.get(station_id))

        frame = stations_frame_from_records(list(records.values()))
        return self._filter_by_bbox(frame, bbox)

    def _fetch_stations(self) -> list[dict]:
        response = httpx.get(f"{self.entry.endpoint}/getTodasEstaciones.php", timeout=30.0)
        response.raise_for_status()
        return response.json()

    def _fetch_latest(self) -> dict[str, dict]:
        response = httpx.get(
            f"{self.entry.endpoint}/getPrecipitacion.php", params={"per": "B30"}, timeout=30.0
        )
        response.raise_for_status()
        return {row["estacion_m"]: row for row in response.json()}

    def _to_record(self, station: dict, latest: dict | None) -> dict:
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": station["estacion_m"],
            "name": station.get("nombre_estacion"),
            "lon": float(station["longitud"]),
            "lat": float(station["latitud"]),
            "compartment": "P",
            "variables": ["precipitacion"],
            "elevation_m": station.get("altitud"),
            "first_obs": None,
            "last_obs": parse_timestamp(latest["fecha_local"]) if latest else None,
            "wsi": None,
            "license": self.license,
            "redistribution_ok": self.redistribution_ok,
            "raw": {
                "tipoestacion": station.get("tipoestacion"),
                "municipio": station.get("municipio"),
                "estado": station.get("estado"),
                "precipitacion_mm": latest.get("precipitacion") if latest else None,
            },
        }
