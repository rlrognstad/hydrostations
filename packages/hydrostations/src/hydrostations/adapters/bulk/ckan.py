"""Generic CKAN Datastore adapter.

CKAN (ckan.org) backs a lot of government open-data portals worldwide
-- found here via Mexico's datos.gob.mx, but genuinely reusable: a new
agency/portal on this protocol is a new register entry, not a new
Python class, same reasoning as kiwis/wfs/socrata.

A dataset's resources become queryable once CKAN has ingested them
into its "Datastore" (`datastore_active: true`, confirmed live via
`package_show`) -- `api/3/action/datastore_search` then returns real
rows as JSON, keyed by `resource_id`, with `limit`/`offset` paging.

No server-side spatial filter -- `datastore_search_sql` (which would
let a `WHERE` clause do real bbox filtering, Socrata-style) is
confirmed live disabled on this deployment ("Action name not known"),
a common CKAN default. Fetched whole per compartment and filtered
client-side via `BulkFileAdapter._filter_by_bbox()`, same shape as
every other source in `adapters/bulk/`.

Each compartment is configured as its own resource_id with its own
field names -- unlike Socrata's one-dataset-split-by-category shape,
CKAN publishers commonly put each network in a genuinely separate
resource with no shared parent query at all (confirmed live: CONAGUA's
hydrometric-station and dam resources happen to share identical field
names, but that's a coincidence of this one publisher, not a CKAN
guarantee).

Confirmed live: this deployment 403s a request carrying httpx's own
default `User-Agent` (`python-httpx/...`) but accepts a plain browser-
looking one -- simple UA sniffing, not a real bot-mitigation challenge
(no cookies, no redirect, no JS). A fixed header is sent on every
request accordingly.

`year_value_field_pattern` exists for a second real shape found on the
same portal: CONAGUA's piezometric/groundwater network has no single
current-value field at all, just one `pne_YYYY` column per year
(1996-2025, confirmed live) -- a sparse annual survey (average 5.4
non-null years per well of a possible 30; 5 of 19,600 wells have none
at all), not telemetry. Used only to derive first_obs/last_obs from
whichever of a row's own columns match the pattern and aren't null --
never read as the reading's own value.
"""

from __future__ import annotations

import re

import geopandas as gpd
import httpx
import pandas as pd

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.base import BulkFileAdapter
from hydrostations.register.models import CkanCompartmentConfig
from hydrostations.schema import parse_timestamp, stations_frame_from_records

# Confirmed live: this deployment 403s httpx's own default User-Agent
# but accepts a plain browser-looking one -- see module docstring.
_HEADERS = {"User-Agent": "Mozilla/5.0"}


class CkanAdapter(BulkFileAdapter):
    protocol = "ckan_datastore"

    def fetch_stations(
        self,
        *,
        bbox: BBox | None = None,
        compartment: str | None = None,
    ) -> gpd.GeoDataFrame:
        cfg = self.entry.ckan
        compartments = [compartment] if compartment else list(self.compartments)

        records = []
        for c in compartments:
            if c not in self.compartments or c not in cfg.compartments:
                continue
            records.extend(self._fetch_compartment(c, cfg.compartments[c]))

        frame = stations_frame_from_records(records)
        return self._filter_by_bbox(frame, bbox)

    def _fetch_compartment(self, compartment: str, cfg: CkanCompartmentConfig) -> list[dict]:
        page_size = self.entry.ckan.page_size
        by_id: dict[str, dict] = {}
        offset = 0
        while True:
            response = httpx.get(
                f"{self.entry.endpoint}/api/3/action/datastore_search",
                params={"resource_id": cfg.resource_id, "limit": page_size, "offset": offset},
                headers=_HEADERS,
                timeout=30.0,
            )
            response.raise_for_status()
            rows = response.json()["result"]["records"]
            for row in rows:
                lat, lon = row.get(cfg.lat_field), row.get(cfg.lon_field)
                if lat is None or lon is None:
                    continue
                row_id = str(row[cfg.id_field])
                # Confirmed live: CONAGUA's hidrometricas resource has
                # one exact duplicate row (same id, same everything) --
                # same skip reasoning as every other adapter's exact-
                # duplicate handling. Keep the first occurrence.
                by_id.setdefault(row_id, self._to_record(row, row_id, compartment, cfg))

            if len(rows) < page_size:
                break
            offset += page_size

        return list(by_id.values())

    def _to_record(
        self, row: dict, row_id: str, compartment: str, cfg: CkanCompartmentConfig
    ) -> dict:
        first_obs, last_obs = self._year_column_obs_range(row, cfg)
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": row_id,
            "name": row.get(cfg.name_field),
            "lon": float(row[cfg.lon_field]),
            "lat": float(row[cfg.lat_field]),
            "compartment": compartment,
            "variables": [],
            "elevation_m": row.get(cfg.elevation_field) if cfg.elevation_field else None,
            "first_obs": first_obs,
            "last_obs": last_obs,
            "wsi": None,
            "license": self.license,
            "redistribution_ok": self.redistribution_ok,
            "raw": {k: v for k, v in row.items() if k != "_id"},
        }

    def _year_column_obs_range(
        self, row: dict, cfg: CkanCompartmentConfig
    ) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
        if cfg.year_value_field_pattern is None:
            return None, None
        pattern = re.compile(cfg.year_value_field_pattern)
        years = [
            int(match.group(1))
            for key, value in row.items()
            if value is not None and (match := pattern.match(key))
        ]
        if not years:
            return None, None
        return parse_timestamp(f"{min(years)}-01-01"), parse_timestamp(f"{max(years)}-01-01")
