"""Generic Esri ArcGIS Feature Server / MapServer protocol adapter.

Esri ArcGIS's query API is a common de facto standard among government
open-data portals worldwide (proven here by HidroWeb/SNIRH's real, no-auth
deployment) -- a new agency on this protocol is a register entry, not a
new Python class. Everything agency-specific (endpoint, field names,
where-clause per compartment, and the optional "native variable" field)
comes from the register entry's `arcgis` config block.

Bbox params (`geometryType=esriGeometryEnvelope`, `inSR=4326`,
`spatialRel=esriSpatialRelIntersects`) are fixed here as genuine Esri REST
mechanics, not configurable -- they don't vary by deployment.

`output_format` and `paging` are the two real exceptions, both forced by
a second deployment (Chile's DGA `Red_Hidrometrica` MapServer):

* HidroWeb speaks `geojson` (`properties`/`geometry.coordinates`); DGA's
  `supportedQueryFormats` is JSON/AMF only -- no geojson, confirmed live,
  and no `/FeatureServer` path either, just `/MapServer`.
  `output_format: json` reads Esri's own shape instead
  (`attributes`/`geometry.x`/`geometry.y`).
* HidroWeb's `resultOffset`/`resultRecordCount` paging (`paging:
  "offset"`, the Esri norm) works normally; DGA's server silently ignores
  `resultOffset` -- confirmed live, every page came back byte-identical
  regardless of offset, which would infinite-loop "offset" paging against
  a real endpoint. `paging: "object_ids"` instead fetches every matching
  `OBJECTID` via `returnIdsOnly` (confirmed live: not subject to
  `maxRecordCount`, the whole id list comes back in one response even
  past 1000), then POSTs the query in `page_size` batches by
  `objectIds` -- GET 404s on a URL that long, POST doesn't.

Esri JSON's date convention is epoch milliseconds, not ISO-8601
(`dates_are_epoch_ms`), which is why `elevation_field`/
`catchment_area_field`/`first_obs_field`/`last_obs_field` exist here too
-- DGA's layer carries real elevation, catchment area, and install/
suspension dates that HidroWeb's doesn't, so the previous hardcoded
`first_obs: None, last_obs: None` stopped being universally true.

A third real deployment (New Zealand's LAWA `MonitoringSiteReferenceData`,
mirrored per-region by each regional council on its own ArcGIS Server)
forced two more fixes, both applied unconditionally since they're safe
no-ops everywhere else:

* `outSR=4326` is now always requested. Confirmed live: Environment
  Canterbury's deployment natively returns geometry in a projected CRS
  (NZTM, metres) under `output_format: json`, not WGS84 -- silently
  wrong lon/lat otherwise. geojson output is already WGS84 per spec, so
  this is a no-op for HidroWeb/DGA.
* `id_field`/`name_field` values are stripped. Confirmed live:
  Canterbury's `SiteID` comes back fixed-width space-padded
  (`"217810              "`); Auckland's doesn't. Harmless to strip
  everywhere.

`extra_endpoints` is the other LAWA-forced addition: each region's data
lives on that council's own ArcGIS Server (same layer name and schema,
confirmed live on two councils, different host per council) rather than
one server serving every region -- the same query (`where`/`outFields`/
paging) is issued against the primary `endpoint` and then each URL in
`extra_endpoints` in turn, concatenating results. HidroWeb/DGA leave it
empty and are unaffected.

`first_obs_field_by_compartment` is LAWA's fourth addition, wiring up
what used to be a documented gap: its `where_by_compartment` flags
(SWQuantity/GWLevel/Rainfall/...) each have their own `*Start` date
field, so one flat `first_obs_field` for the whole source can't work --
confirmed live, different compartments start on different dates at the
same site. WQ's own where-clause ORs three quality domains together
(SWQuality/RWQuality/LWQuality), so it maps to a *list* of fields
instead of one; the earliest non-null date among them is used (a small
number of real Canterbury sites, confirmed live, flag more than one
domain). Falls back to `first_obs_field` for any compartment not
listed, so DGA/HidroWeb (one field for the whole source) are unaffected.

A fourth real deployment (Ohio EPA's groundwater monitoring network)
forced one more fix: results are now deduped by `source_id`, first
occurrence wins. Confirmed live: one well (well_id 620, "Miller
Lumber") comes back as two otherwise-identical rows -- a real exact-
duplicate row in the source (313 total rows, well under one page, so
not a pagination artifact), same reasoning as every bulk adapter's
exact-duplicate handling. A safe no-op for HidroWeb/DGA/LAWA, none of
which have this.
"""

from __future__ import annotations

from datetime import UTC, datetime

import geopandas as gpd
import httpx
import pandas as pd
from pandas.errors import OutOfBoundsDatetime

from hydrostations.adapters.base import BBox, SourceAdapter
from hydrostations.schema import parse_timestamp, stations_frame_from_records


class ArcGisFeatureServerAdapter(SourceAdapter):
    protocol = "arcgis_feature_server"

    def fetch_stations(
        self,
        *,
        bbox: BBox | None = None,
        compartment: str | None = None,
    ) -> gpd.GeoDataFrame:
        compartments = [compartment] if compartment else list(self.compartments)
        records = []
        for c in compartments:
            if c not in self.compartments:
                continue
            records.extend(self._fetch_compartment(bbox=bbox, compartment=c))
        return stations_frame_from_records(records)

    def _fetch_compartment(self, *, bbox: BBox | None, compartment: str) -> list[dict]:
        cfg = self.entry.arcgis
        base_params = {"where": cfg.where_by_compartment[compartment], "outSR": "4326"}
        if bbox is not None:
            base_params["geometry"] = (
                f"{bbox.min_lon},{bbox.min_lat},{bbox.max_lon},{bbox.max_lat}"
            )
            base_params["geometryType"] = "esriGeometryEnvelope"
            base_params["inSR"] = "4326"
            base_params["spatialRel"] = "esriSpatialRelIntersects"

        # Confirmed live on Ohio EPA's groundwater layer: one well
        # (well_id 620, "Miller Lumber") comes back as two otherwise-
        # identical rows -- a real exact-duplicate row in the source,
        # not a pagination artifact (313 rows, well under one page).
        # Deduped by source_id, first occurrence wins, same reasoning
        # as every bulk adapter's exact-duplicate handling; a safe
        # no-op for HidroWeb/DGA/LAWA, none of which have this.
        by_id: dict[str, dict] = {}
        for url in (self.entry.endpoint, *cfg.extra_endpoints):
            if cfg.paging == "object_ids":
                features = self._fetch_by_object_ids(url, base_params)
            else:
                features = self._fetch_by_offset(url, base_params)
            for f in features:
                record = self._feature_to_record(f, compartment)
                by_id.setdefault(record["source_id"], record)
        return list(by_id.values())

    def _fetch_by_offset(self, url: str, base_params: dict) -> list[dict]:
        cfg = self.entry.arcgis
        params = {
            **base_params,
            "outFields": ",".join(cfg.out_fields),
            "f": cfg.output_format,
        }
        features = []
        offset = 0
        while True:
            page_params = {
                **params,
                "resultRecordCount": str(cfg.page_size),
                "resultOffset": str(offset),
            }
            response = httpx.get(url, params=page_params, timeout=30.0)
            response.raise_for_status()
            page = response.json().get("features", [])
            features.extend(page)
            if len(page) < cfg.page_size:
                break
            offset += cfg.page_size
        return features

    def _fetch_by_object_ids(self, url: str, base_params: dict) -> list[dict]:
        cfg = self.entry.arcgis
        id_response = httpx.get(
            url,
            params={**base_params, "returnIdsOnly": "true", "f": "json"},
            timeout=30.0,
        )
        id_response.raise_for_status()
        object_ids = id_response.json().get("objectIds") or []

        features = []
        for i in range(0, len(object_ids), cfg.page_size):
            batch = object_ids[i : i + cfg.page_size]
            response = httpx.post(
                url,
                data={
                    "objectIds": ",".join(str(oid) for oid in batch),
                    "outFields": ",".join(cfg.out_fields),
                    "f": cfg.output_format,
                },
                timeout=30.0,
            )
            response.raise_for_status()
            features.extend(response.json().get("features", []))
        return features

    def _feature_to_record(self, feature: dict, compartment: str) -> dict:
        cfg = self.entry.arcgis
        if cfg.output_format == "json":
            props = feature["attributes"]
            lon, lat = feature["geometry"]["x"], feature["geometry"]["y"]
        else:
            props = feature["properties"]
            lon, lat = feature["geometry"]["coordinates"]
        variable = props.get(cfg.variable_field) if cfg.variable_field else None
        name = props.get(cfg.name_field)
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": str(props[cfg.id_field]).strip(),
            "name": name.strip() or None if isinstance(name, str) else name,
            "lon": lon,
            "lat": lat,
            "compartment": compartment,
            "variables": [variable] if variable else [],
            "elevation_m": self._to_float(props.get(cfg.elevation_field)),
            "catchment_area_km2": self._to_float(props.get(cfg.catchment_area_field)),
            "first_obs": self._resolve_first_obs(props, compartment),
            "last_obs": self._parse_date(props.get(cfg.last_obs_field)),
            "wsi": None,
            "license": self.license,
            "redistribution_ok": self.redistribution_ok,
            "raw": props,
        }

    def _resolve_first_obs(self, props: dict, compartment: str) -> pd.Timestamp | None:
        cfg = self.entry.arcgis
        per_compartment = cfg.first_obs_field_by_compartment or {}
        fields = per_compartment.get(compartment, cfg.first_obs_field)
        if fields is None:
            return None
        if isinstance(fields, str):
            fields = [fields]
        dates = [d for f in fields if (d := self._parse_date(props.get(f))) is not None]
        return min(dates) if dates else None

    @staticmethod
    def _to_float(value: object) -> float | None:
        try:
            return float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None

    def _parse_date(self, value: object) -> pd.Timestamp | None:
        if value is None:
            return None
        if self.entry.arcgis.dates_are_epoch_ms:
            try:
                ts = pd.Timestamp(datetime.fromtimestamp(value / 1000, tz=UTC)).tz_localize(None)
            except (ValueError, OverflowError, OutOfBoundsDatetime):
                return None
            # Confirmed live on DGA: at least one record carries a
            # year-9999 sentinel. pd.Timestamp itself tolerates it (modern
            # pandas isn't ns-only), but the shared frame builder's column
            # is fixed datetime64[ns] -- out of *that* range is null, not
            # an overflow.
            if ts < pd.Timestamp.min or ts > pd.Timestamp.max:
                return None
            return ts
        return parse_timestamp(value if isinstance(value, str) else None)
