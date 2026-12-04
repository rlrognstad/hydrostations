"""Generic OGC WFS 2.0 protocol adapter.

WFS 2.0 is a real, widely-used OGC standard -- GeoServer backs a lot of
government open data (proven here by GGMN's real deployment). A new
agency on this protocol is a register entry, not a new Python class.
Endpoint, page size, and per-compartment collection config (type name,
id/name/start/end field names) all come from the register entry's `wfs`
config block.

`sort_by` is an optional workaround knob, not a spec requirement: some
GeoServer deployments (verified on GGMN's and, for a different trigger,
Argentina's INA) throw a server-side error when `startIndex` paging has
no explicit sort to anchor on -- INA's is blunter, a plain
`IOException("Cannot do natural order without a primary key...")` on any
paged request at all, confirmed live. A future WFS source without that
bug just omits it.

`cql_filter`/`variable_field` on a collection exist for a second real
shape this protocol didn't have yet: one shared layer covering several
compartments via an attribute, rather than one layer per compartment.
INA's `estaciones_view` is `tipo='H'` for Q, `tipo IN ('P','M')` for P,
`tipo='E'` for SW -- `CQL_FILTER` is GeoServer-specific, not core WFS,
but as standard as WFS itself gets in practice. GGMN's single
groundwater layer needs neither.

A `cql_filter`'d collection also needs `geometry_field`: confirmed live
on both INA and DINAGUA, GeoServer's WFS KVP implementation rejects a
request carrying both a native `bbox` parameter and `CQL_FILTER` at
once ("bbox and cql_filter both specified but are mutually exclusive")
-- a real, previously-undetected bug (no existing test exercised the
bbox+cql_filter combination; GGMN, the only bbox-tested source at the
time, has no `cql_filter`). A bbox query against such a collection now
folds the box into the CQL filter itself instead, via GeoServer's ECQL
`BBOX(geometryField, minx, miny, maxx, maxy, srsName)` function --
`geometry_field` is that function's first argument, the layer's own
geometry property name (confirmed live to vary per deployment: INA's
is `geom`, DINAGUA's is `the_geom`). The plain `bbox` KVP param is
still used as before for any collection without a `cql_filter`.

`srsName=EPSG:4326` is now requested unconditionally on every GetFeature
call, same reasoning as `arcgis_feature_server`'s `outSR=4326`: confirmed
live, Uruguay's DINAGUA GeoServer natively returns geometry in a
projected CRS (UTM, metres), not WGS84, under its default SRS. A no-op
for deployments already in 4326 (GGMN, INA).

`catchment_area_km2_field` exists for the same reason `arcgis`'s
elevation/catchment fields do -- DINAGUA's station catalogue carries a
real catchment area that GGMN's/INA's layers don't.

A compartment's entry in `collections` can be a single collection or a
list of them -- a third real shape, also DINAGUA's: its GW compartment
has to be assembled from two genuinely different layers (a handful of
"Piezométrica" rows living inside the same catalogue view used for Q,
plus a much larger dedicated wells layer), not just one layer filtered
one way like INA's or GGMN's single-layer compartments.

Timestamp normalization (tz-aware "...Z" input -> tz-naive output, to
match the shared schema's naive datetime64[ns] columns) is handled via
`schema.parse_timestamp()` -- a genuinely cross-adapter concern (Hub'Eau
needs the same normalization for a different reason: date-only strings),
not WFS/GGMN-specific. That shared helper is also where a source's own
"still active" sentinel date (DINAGUA's wells use year 3000) gets nulled
rather than left to overflow pandas' nanosecond bounds later.
"""

from __future__ import annotations

import geopandas as gpd
import httpx

from hydrostations.adapters.base import BBox, SourceAdapter
from hydrostations.register.models import WfsCollectionConfig
from hydrostations.schema import parse_timestamp, stations_frame_from_records


class WfsAdapter(SourceAdapter):
    protocol = "wfs"

    def fetch_stations(
        self,
        *,
        bbox: BBox | None = None,
        compartment: str | None = None,
    ) -> gpd.GeoDataFrame:
        cfg = self.entry.wfs
        compartments = [compartment] if compartment else list(self.compartments)
        records = []
        for c in compartments:
            if c not in self.compartments or c not in cfg.collections:
                continue
            records.extend(self._fetch_collection(bbox=bbox, compartment=c))
        return stations_frame_from_records(records)

    def _fetch_collection(self, *, bbox: BBox | None, compartment: str) -> list[dict]:
        cfg = self.entry.wfs
        entry = cfg.collections[compartment]
        collections = entry if isinstance(entry, list) else [entry]
        records = []
        for collection in collections:
            records.extend(
                self._fetch_one(bbox=bbox, compartment=compartment, collection=collection)
            )
        return records

    def _fetch_one(
        self, *, bbox: BBox | None, compartment: str, collection: WfsCollectionConfig
    ) -> list[dict]:
        cfg = self.entry.wfs
        records = []
        start_index = 0
        while True:
            params = {
                "service": "WFS",
                "version": cfg.version,
                "request": "GetFeature",
                "typeNames": collection.type_name,
                "outputFormat": "application/json",
                "srsName": "EPSG:4326",
                "count": str(cfg.page_size),
                "startIndex": str(start_index),
            }
            if cfg.sort_by:
                params["sortBy"] = cfg.sort_by
            if collection.cql_filter:
                cql = collection.cql_filter
                if bbox is not None:
                    # GeoServer rejects a native `bbox` param combined
                    # with CQL_FILTER (confirmed live on INA and
                    # DINAGUA) -- fold the box into the filter itself
                    # instead, same reasoning as the module docstring.
                    cql = (
                        f"({cql}) AND BBOX({collection.geometry_field},"
                        f"{bbox.min_lon},{bbox.min_lat},{bbox.max_lon},{bbox.max_lat},"
                        "'EPSG:4326')"
                    )
                params["CQL_FILTER"] = cql
            elif bbox is not None:
                params["bbox"] = (
                    f"{bbox.min_lon},{bbox.min_lat},{bbox.max_lon},{bbox.max_lat},EPSG:4326"
                )

            response = httpx.get(self.entry.endpoint, params=params, timeout=60.0)
            response.raise_for_status()
            features = response.json().get("features", [])
            records.extend(
                self._feature_to_record(f, compartment, collection)
                for f in features
                # A minority of rows come back with a null geometry
                # (confirmed live: INA's estaciones_view) -- a station
                # with no location isn't usable data, same reasoning as
                # KiWIS's empty-string lat/lon skip.
                if f.get("geometry") is not None
            )

            if len(features) < cfg.page_size:
                break
            start_index += cfg.page_size

        return records

    def _feature_to_record(
        self, feature: dict, compartment: str, collection: WfsCollectionConfig
    ) -> dict:
        props = feature["properties"]
        lon, lat = feature["geometry"]["coordinates"]
        variable = props.get(collection.variable_field) if collection.variable_field else None
        catchment = None
        if collection.catchment_area_km2_field:
            try:
                catchment = float(props.get(collection.catchment_area_km2_field))
            except (TypeError, ValueError):
                catchment = None
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": str(props[collection.id_field]),
            "name": props.get(collection.name_field),
            "lon": lon,
            "lat": lat,
            "compartment": compartment,
            "variables": [variable] if variable else [],
            "catchment_area_km2": catchment,
            "first_obs": parse_timestamp(props.get(collection.start_field)),
            "last_obs": parse_timestamp(props.get(collection.end_field)),
            "wsi": None,
            "license": self.license,
            "redistribution_ok": self.redistribution_ok,
            "raw": props,
        }
