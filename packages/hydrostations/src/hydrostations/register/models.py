"""Pydantic models for the source register.

Every source (agency/network) is declared as one YAML entry under
`register/sources/`. The entry's `protocol` field discriminates which
adapter class handles it and which protocol-specific config block
(`kiwis`/`wfs`/`arcgis`/`nwis`/`wise`) it must carry.

Protocol adapters (kiwis, wfs, arcgis_feature_server) are truly reusable --
a new agency on one of these protocols is a new register entry, not a new
Python class. Bespoke adapters (nwis_rdb, wise_discodata) still get a
register entry for their metadata (license, coverage, compartments), but
their fetch logic stays hand-written Python; the register just carries the
config values that logic reads instead of module constants.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter, field_validator, model_validator

from hydrostations.adapters.base import BBox
from hydrostations.schema import COMPARTMENTS, SOURCE_CLASSES


class SourceEntryBase(BaseModel):
    source_id: str
    name: str
    operator: str
    # agency: official national/subnational hydrological or met service.
    # research: academic compilation or observatory. citizen: volunteer /
    # crowd-sourced network. Lets a downstream consumer include/exclude/
    # weight sources differently -- required, not defaulted to "agency",
    # since guessing wrong here is worse than being forced to decide.
    source_class: str
    endpoint: str
    compartments: list[str]
    license: str
    redistribution_ok: bool = True
    coverage: list[tuple[float, float, float, float]]
    live: bool = True
    # NWIS's own bbox-size API limit is what originally motivated this --
    # opt-in per source, not blanket, since a coverage bbox is a coarse
    # hand-declared approximation and skipping on it can suppress genuinely
    # valid results near the edge for sources that don't need the guard.
    skip_out_of_coverage: bool = False
    notes: str | None = None

    @field_validator("compartments")
    @classmethod
    def _known_compartments(cls, v: list[str]) -> list[str]:
        bad = set(v) - set(COMPARTMENTS)
        if bad:
            raise ValueError(f"unknown compartment codes: {sorted(bad)}")
        return v

    @field_validator("source_class")
    @classmethod
    def _known_source_class(cls, v: str) -> str:
        if v not in SOURCE_CLASSES:
            raise ValueError(f"unknown source_class {v!r}, must be one of {SOURCE_CLASSES}")
        return v

    def coverage_bboxes(self) -> tuple[BBox, ...]:
        return tuple(BBox(*c) for c in self.coverage)


class KiwisConfig(BaseModel):
    datasource: str = "0"
    id_field: str
    name_field: str
    lat_field: str
    lon_field: str
    return_fields: list[str]
    parameter_type_by_compartment: dict[str, str]


class KiwisEntry(SourceEntryBase):
    protocol: Literal["kiwis"]
    kiwis: KiwisConfig


class WfsCollectionConfig(BaseModel):
    type_name: str
    id_field: str = "id"
    name_field: str = "name"
    start_field: str | None = None
    end_field: str | None = None
    # Optional GeoServer CQL_FILTER attribute predicate -- for a single
    # shared layer that covers multiple compartments via a type field
    # (e.g. Argentina INA's estaciones_view, filtered by `tipo`) rather
    # than one layer per compartment (GGMN's groundwater layer needs
    # neither this nor variable_field).
    cql_filter: str | None = None
    # Required alongside cql_filter -- confirmed live on both INA and
    # DINAGUA, GeoServer's WFS KVP implementation rejects a request
    # that carries both a native `bbox` parameter and `CQL_FILTER`
    # ("bbox and cql_filter both specified but are mutually exclusive").
    # A bbox query against a `cql_filter`'d collection instead folds the
    # box into the CQL filter itself via GeoServer's ECQL `BBOX(field,
    # minx, miny, maxx, maxy, srsName)` function -- this is that
    # function's first argument, the layer's own geometry property name
    # (confirmed live to vary per deployment: INA's is `geom`, DINAGUA's
    # is `the_geom`).
    geometry_field: str | None = None
    # Optional native "type" field, surfaced as Station.variables.
    variable_field: str | None = None
    # Optional catchment-area field, in km2 (e.g. Uruguay DINAGUA's
    # "Area (km2)") -- not every layer has an equivalent.
    catchment_area_km2_field: str | None = None

    @model_validator(mode="after")
    def _geometry_field_required_with_cql_filter(self) -> WfsCollectionConfig:
        if self.cql_filter and not self.geometry_field:
            raise ValueError("geometry_field is required alongside cql_filter")
        return self


class WfsConfig(BaseModel):
    version: str = "2.0.0"
    page_size: int = 1000
    # Workaround knob, not a spec requirement: some GeoServer deployments
    # (verified on GGMN's) throw a server-side NullPointerException when
    # startIndex is combined with a bbox filter but no explicit sort.
    sort_by: str | None = None
    # A compartment is usually one layer (GGMN/INA's shapes: one layer per
    # compartment, or one shared layer split by cql_filter), but Uruguay's
    # DINAGUA needs its GW compartment assembled from two genuinely
    # different layers (a handful of "Piezométrica" rows inside the same
    # catalogue view used for Q, plus a much larger dedicated wells layer)
    # -- a list of collections fetched and concatenated for the compartment.
    collections: dict[str, WfsCollectionConfig | list[WfsCollectionConfig]]


class WfsEntry(SourceEntryBase):
    protocol: Literal["wfs"]
    wfs: WfsConfig


class ArcGisConfig(BaseModel):
    page_size: int = 1000
    id_field: str
    name_field: str
    out_fields: list[str]
    where_by_compartment: dict[str, str]
    # Optional: a field whose value represents the "native variable" for a
    # record (e.g. HidroWeb's TipoEstacao). Not every ArcGIS Feature Service
    # has an equivalent single field, so this stays config-driven rather
    # than assumed.
    variable_field: str | None = None
    # "geojson" works for every deployment confirmed so far except Chile's
    # DGA MapServer, whose supportedQueryFormats is JSON/AMF only -- no
    # geojson. "json" reads Esri's own JSON shape instead
    # (`attributes`/`geometry.x`/`geometry.y` rather than
    # `properties`/`geometry.coordinates`).
    output_format: Literal["geojson", "json"] = "geojson"
    # "offset" is resultOffset/resultRecordCount GET paging, the Esri norm
    # (HidroWeb). "object_ids" is for servers that silently ignore
    # resultOffset -- confirmed live on DGA: every page came back
    # byte-identical regardless of offset, which would infinite-loop
    # "offset" paging. object_ids instead fetches every matching OBJECTID
    # via returnIdsOnly (not subject to maxRecordCount, confirmed live),
    # then POSTs the query in page_size batches by objectIds -- GET hits a
    # URL-length 404 past a few hundred ids, POST doesn't.
    paging: Literal["offset", "object_ids"] = "offset"
    elevation_field: str | None = None
    catchment_area_field: str | None = None
    first_obs_field: str | None = None
    last_obs_field: str | None = None
    # Optional override of first_obs_field for sources where "when did
    # monitoring start" genuinely depends on which compartment you're
    # asking about -- confirmed live on LAWA: `where_by_compartment`'s
    # own Q/GW/P flags each have their own *Start date field
    # (SWQuantityStart/GWLevelStart/RainfallStart), and because WQ's own
    # where-clause is an OR across three quality domains
    # (SWQuality/RWQuality/LWQuality), a compartment can map to a list
    # of fields instead of one -- the earliest non-null date among them
    # is used (a small number of real sites, confirmed live, flag more
    # than one WQ domain and would otherwise need to pick arbitrarily).
    # Falls back to first_obs_field for any compartment not listed here.
    first_obs_field_by_compartment: dict[str, str | list[str]] | None = None
    # Esri JSON's own date convention (confirmed on Chile's DGA deployment)
    # is epoch milliseconds, not ISO-8601 -- set when first/last_obs_field
    # need that conversion instead of schema.parse_timestamp's ISO parsing.
    dates_are_epoch_ms: bool = False
    # Additional full query URLs to fan the same query out across, for
    # sources federated across independently-hosted-but-identically-shaped
    # servers -- confirmed on New Zealand's LAWA MonitoringSiteReferenceData,
    # where each regional council runs its own ArcGIS Server with the same
    # layer/schema. `endpoint` stays the primary (first) one.
    extra_endpoints: list[str] = Field(default_factory=list)


class ArcGisEntry(SourceEntryBase):
    protocol: Literal["arcgis_feature_server"]
    arcgis: ArcGisConfig


class OgcFeaturesCollectionConfig(BaseModel):
    collection: str
    id_field: str
    name_field: str


class OgcFeaturesConfig(BaseModel):
    page_size: int = 500
    collections: dict[str, OgcFeaturesCollectionConfig]


class OgcFeaturesEntry(SourceEntryBase):
    protocol: Literal["ogc_features"]
    ogc_features: OgcFeaturesConfig


class SocrataConfig(BaseModel):
    dataset_id: str  # the Socrata "4x4" resource id, e.g. "hp9r-jxuu"
    # May be a dotted path (e.g. "more_information.url") into a nested
    # JSON field rather than a flat top-level one -- confirmed live need:
    # Colorado DWR's groundwater-well dataset has no field that's
    # actually unique per well (its obvious candidates, `locnum` and
    # `well_name`, both turn out live to be shared by multiple distinct
    # wells -- paired shallow/deep wells at one site, confirmed via a
    # real example); the only genuinely unique value is a numeric id
    # embedded in a URL inside a nested `more_information` object.
    id_field: str
    name_field: str
    lat_field: str
    lon_field: str
    elevation_field: str | None = None
    first_obs_field: str | None = None
    last_obs_field: str | None = None
    # strptime pattern for first/last obs when they aren't ISO-8601
    # (IDEAM's are "DD/MM/YYYY"); None -> best-effort ISO parsing.
    date_format: str | None = None
    # Optional: a regex with one capture group, applied to whatever
    # string value `id_field` resolves to -- the captured group becomes
    # source_id instead of the raw value. Added for Colorado DWR's
    # `more_information.url` (e.g. ".../WaterLevels/1255" -> "1255").
    id_field_pattern: str | None = None
    # A record's native station-type field, and which of its values feed
    # each compartment -- config-driven, same reasoning as GHCN's
    # element_by_compartment. Both optional together: a dataset with no
    # native category field at all (confirmed live: Colorado DWR's
    # groundwater-well dataset is single-compartment, GW only, with
    # nothing to split) just omits both and every declared compartment
    # is served unfiltered by category.
    category_field: str | None = None
    category_by_compartment: dict[str, list[str]] | None = None
    # Optional static SoQL predicate, always ANDed in regardless of
    # category/bbox -- for excluding known-bad rows server-side, same
    # reasoning as `arcgis.where_by_compartment` doing double duty for
    # Ohio's sign-flip/null-location findings. Added for Colorado DWR:
    # confirmed live, a cluster of ~55 historical (1980s) wells carry
    # coordinates in south-central Nebraska, nowhere near their own
    # South Platte Basin naming (`SB...`) -- a real geocoding error in
    # the source, not a guess.
    extra_where: str | None = None
    page_size: int = 1000

    @model_validator(mode="after")
    def _category_fields_travel_together(self) -> SocrataConfig:
        if (self.category_field is None) != (self.category_by_compartment is None):
            raise ValueError(
                "category_field and category_by_compartment must both be set or both omitted"
            )
        return self


class SocrataEntry(SourceEntryBase):
    protocol: Literal["socrata"]
    socrata: SocrataConfig


class CkanCompartmentConfig(BaseModel):
    # CKAN's Datastore API (`api/3/action/datastore_search`) is queried
    # per resource, not per dataset -- unlike Socrata's one-dataset-
    # split-by-category shape, a CKAN portal commonly publishes each
    # compartment as its own separate resource_id entirely (confirmed
    # live: CONAGUA's hydrometric-station and dam resources share
    # identical field names, but are two different resource_ids with no
    # shared parent query at all).
    resource_id: str
    id_field: str
    name_field: str
    lat_field: str
    lon_field: str
    elevation_field: str | None = None
    # Optional: for a resource where each year's reading is its own
    # column rather than a single current-value field (confirmed live:
    # CONAGUA's piezometric/groundwater network publishes one `pne_YYYY`
    # column per year, 1996-2025, "profundidad al nivel estatico" --
    # a sparse annual survey, not telemetry) -- a regex with one capture
    # group for the year, used only to derive first_obs/last_obs (the
    # earliest/latest year with a non-null value in that row), never
    # scanned for the reading's own magnitude.
    year_value_field_pattern: str | None = None


class CkanConfig(BaseModel):
    # `datastore_search`'s own `limit`/`offset` paging. No confirmed
    # server-enforced cap on this deployment (a 19,600-row resource
    # came back whole in one call with limit=50000), but paginated
    # defensively anyway, same reasoning as every other protocol here.
    page_size: int = 5000
    compartments: dict[str, CkanCompartmentConfig]


class CkanEntry(SourceEntryBase):
    protocol: Literal["ckan_datastore"]
    ckan: CkanConfig


class NwisConfig(BaseModel):
    site_type_by_compartment: dict[str, str]
    param_code_by_compartment: dict[str, str]


class NwisEntry(SourceEntryBase):
    protocol: Literal["nwis_rdb"]
    nwis: NwisConfig


class HubeauCompartmentConfig(BaseModel):
    path: str
    id_field: str
    name_field: str
    lon_field: str
    lat_field: str
    first_obs_field: str | None = None
    last_obs_field: str | None = None


class HubeauConfig(BaseModel):
    page_size: int = 1000
    compartments: dict[str, HubeauCompartmentConfig]


class HubeauEntry(SourceEntryBase):
    protocol: Literal["hubeau"]
    hubeau: HubeauConfig


class WiseConfig(BaseModel):
    table: str
    page_size: int = 5000
    zone_types_by_compartment: dict[str, list[str]]


class WiseEntry(SourceEntryBase):
    protocol: Literal["wise_discodata"]
    wise: WiseConfig


class SieremConfig(BaseModel):
    # The master index KML: every per-basin/per-station-type station file
    # listed as a <NetworkLink> href. SieremGoogleBassin.kml (by drainage
    # basin) is the complete one.
    index_kml: str = "SieremGoogleBassin.kml"
    # Which filename type-suffix tokens feed each compartment -- SIEREM
    # names its station files <BASIN><TYPE>.kml (HYDRO, PLUVI, PLGRA,
    # SYNOP, CLIMA, METEO, AGRO, AGROB, CATCH). Only the unambiguous types
    # are mapped by default; SYNOP/CLIMA/METEO stations also record
    # rainfall and could be folded into P here without a code change,
    # same reasoning as GHCN's element_by_compartment.
    type_by_compartment: dict[str, list[str]] = Field(
        default_factory=lambda: {"Q": ["HYDRO"], "P": ["PLUVI", "PLGRA"]}
    )


class SieremEntry(SourceEntryBase):
    protocol: Literal["bulk_kml"]
    live: bool = False
    # Every SieremConfig field is defaulted, so the block is optional in YAML.
    sierem: SieremConfig = Field(default_factory=SieremConfig)


class NrfaConfig(BaseModel):
    id_field: str = "id"
    name_field: str = "name"
    lon_field: str = "longitude"
    lat_field: str = "latitude"
    fields: list[str]


class NrfaEntry(SourceEntryBase):
    protocol: Literal["nrfa_ws"]
    nrfa: NrfaConfig


class SnotelConfig(BaseModel):
    network_code_by_compartment: dict[str, str]


class SnotelEntry(SourceEntryBase):
    protocol: Literal["snotel_awdb"]
    snotel: SnotelConfig


class CocorahsConfig(BaseModel):
    # No "all states" mode exists (confirmed live: it crashes the server)
    # and no bbox filter either -- the full inventory is one request per
    # jurisdiction, so the jurisdiction list itself is real, tunable config.
    states: list[str]


class CocorahsEntry(SourceEntryBase):
    protocol: Literal["cocorahs_export"]
    cocorahs: CocorahsConfig


class GhcndConfig(BaseModel):
    stations_path: str = "ghcnd-stations.txt"
    inventory_path: str = "ghcnd-inventory.txt"
    # e.g. {P: [PRCP]} -- a station is included in a compartment if the
    # inventory lists any of that compartment's elements for it.
    element_by_compartment: dict[str, list[str]]


class GhcndEntry(SourceEntryBase):
    protocol: Literal["ghcnd_bulk"]
    ghcnd: GhcndConfig


class GrdcConfig(BaseModel):
    # The zip's own internal filename -- kept configurable rather than
    # hardcoded in case BfG ever renames it, same reasoning as GHCN's
    # stations_path/inventory_path.
    xlsx_member: str = "GRDC_Stations.xlsx"


class GrdcEntry(SourceEntryBase):
    protocol: Literal["grdc_ftp"]
    grdc: GrdcConfig


class IsmnConfig(BaseModel):
    # Which of the JSON's free-text native variable labels count toward
    # each compartment -- config-driven, not hardcoded, same reasoning as
    # GHCN's element_by_compartment. A station can match more than one
    # compartment and gets one record per match.
    variable_by_compartment: dict[str, list[str]]


class IsmnEntry(SourceEntryBase):
    protocol: Literal["ismn_bulk"]
    ismn: IsmnConfig


class AmerifluxEntry(SourceEntryBase):
    # No config block -- nothing protocol-specific to declare: a single
    # compartment and fixed sub-paths under `endpoint`.
    protocol: Literal["ameriflux_bulk"]


class WqpEntry(SourceEntryBase):
    # No config block -- one compartment (WQ), one Station-search endpoint,
    # no per-compartment split, same reasoning as AmerifluxEntry. Bespoke
    # rather than bulk: WQP has a real server-side bBox filter.
    protocol: Literal["wqp_station"]


class PsmslConfig(BaseModel):
    # Which of PSMSL's per-dataset station lists to read. Metric (default)
    # is PSMSL's full holdings; the RLR subset
    # ("rlr.monthly.data/filelist.txt") is the datum-continuous, QC'd set
    # recommended for sea-level trend analysis -- kept configurable, same
    # reasoning as GHCN's stations_path.
    filelist_path: str = "met.monthly.data/filelist.txt"


class PsmslEntry(SourceEntryBase):
    protocol: Literal["psmsl_filelist"]
    # Every PsmslConfig field is defaulted, so the block is optional in YAML.
    psmsl: PsmslConfig = Field(default_factory=PsmslConfig)


class GlobeConfig(BaseModel):
    # GLOBE's API-name for each measurement protocol that feeds a
    # compartment -- config-driven, same reasoning as GHCN's
    # element_by_compartment. `precipitations` is deliberately not mapped
    # by default (very high volume, and P is already well covered); add it
    # to a `P` key here to include it.
    protocols_by_compartment: dict[str, list[str]]
    # GLOBE has no station endpoint -- sites are derived by aggregating
    # measurements, so a start date bounds which sites appear (and floors
    # their first_obs). Sites with no observation since this date are
    # omitted.
    start_date: str = "2019-01-01"
    page_size: int = 5000


class GlobeEntry(SourceEntryBase):
    protocol: Literal["globe_api"]
    globe: GlobeConfig


class OpwConfig(BaseModel):
    # Per OPW's own API terms, only station refs in this inclusive range
    # are cleared for republication -- a handful of real stations (internal
    # or third-party gauges) fall outside it, so redistribution_ok is set
    # per-record rather than copied uniformly from the register entry, same
    # pattern as AmeriFlux's CC BY 4.0 / Legacy split.
    redistribution_ref_max: int = 41000


class OpwEntry(SourceEntryBase):
    protocol: Literal["opw_waterlevel"]
    # Every OpwConfig field is defaulted, so the block is optional in YAML.
    opw: OpwConfig = Field(default_factory=OpwConfig)


class DmhEntry(SourceEntryBase):
    # No config block -- nothing protocol-specific to declare: a single
    # compartment, one flat JSON endpoint with metadata and the latest
    # observation bundled together, same reasoning as AmeriFlux.
    protocol: Literal["dmh_emas"]


class InsivumehConfig(BaseModel):
    # A public Google My Maps KML export -- Q, 68 real hydrological
    # stations, confirmed live, mixed with ~47 basin-outline polygons
    # (skipped, same reasoning as SIEREM's <BASIN>B.kml).
    hydro_kml_url: str
    # A static server-rendered Folium page (automatic weather-station
    # network) -- P, 216 stations, confirmed live, each popup's content
    # embedded as a base64 data: URI iframe rather than plain HTML.
    automatic_stations_url: str


class InsivumehEntry(SourceEntryBase):
    protocol: Literal["insivumeh_mixed"]
    insivumeh: InsivumehConfig


class DhmNpConfig(BaseModel):
    # A CodeIgniter AJAX endpoint (POST, no payload needed) -- the full
    # river-watch station list (id/name/basin/district/waterLevel/
    # warning/danger level), confirmed live, but with no coordinates.
    table_url: str
    # Per-station detail page -- the only place coordinates/elevation
    # exist, confirmed live (embedded server-side as a `var river =
    # '{...}';` JSON blob, not fetched via its own AJAX call). `{id}` is
    # replaced with the station's id from `table_url`'s response.
    detail_url_template: str


class DhmNpEntry(SourceEntryBase):
    protocol: Literal["dhm_np_hydrology"]
    dhm_np: DhmNpConfig


class NeaEntry(SourceEntryBase):
    # No config block -- nothing protocol-specific to declare: a single
    # compartment, one flat JSON endpoint with station metadata (incl.
    # real lat/lon) and the latest reading bundled together, same
    # reasoning as DMH.
    protocol: Literal["nea_rainfall"]


class RwbConfig(BaseModel):
    # The water portal's two real-time dashboard pages (Drupal, server-
    # rendered) each embed one radio-button input per station, whose
    # `value` is the station's AQUARIUS time-series identifier
    # (`{Parameter}.{Label}@{Identifier}@{UniqueId}`, confirmed live) --
    # no separate catalogue/station-list endpoint exists.
    station_list_url_by_compartment: dict[str, str]
    # The Drupal AJAX proxy to AQUARIUS Time-Series -- `{series_id}` is
    # one of the identifiers scraped above. Returns both full station
    # metadata (real lat/lon/elevation, confirmed live) and recent
    # readings in one call, so no second per-station request is needed.
    detail_url_template: str


class RwbEntry(SourceEntryBase):
    protocol: Literal["rwb_waterportal"]
    rwb: RwbConfig


class NbiConfig(BaseModel):
    # One Drupal page server-renders the *entire* regional station set
    # as a literal `var markers = [...]` JSON array baked into the
    # page's HTML -- confirmed live, no auth, no per-station request
    # needed (lighter than every other embedded-JSON source in this
    # register, including DHM Nepal's and INSIVUMEH's). Each marker's
    # own `url` points to a login-gated DataSight Cloud portal for the
    # actual time-series values, so first_obs/last_obs stay null here
    # -- only the catalogue (name/coordinates/sensor+station type) is
    # reachable without an account.
    page_url: str


class NbiEntry(SourceEntryBase):
    protocol: Literal["nbi_hydromet_markers"]
    nbi: NbiConfig


class ConaguaEntry(SourceEntryBase):
    # No config block -- nothing protocol-specific to declare: both
    # endpoints are fixed suffixes of `endpoint` (SMN's SIVEA tool),
    # same reasoning as OpwEntry/DmhEntry/AmerifluxEntry/NeaEntry.
    protocol: Literal["conagua_sivea"]


SourceEntry = Annotated[
    KiwisEntry
    | WfsEntry
    | ArcGisEntry
    | OgcFeaturesEntry
    | NwisEntry
    | WiseEntry
    | HubeauEntry
    | SieremEntry
    | NrfaEntry
    | SnotelEntry
    | CocorahsEntry
    | GhcndEntry
    | GrdcEntry
    | IsmnEntry
    | AmerifluxEntry
    | WqpEntry
    | PsmslEntry
    | SocrataEntry
    | GlobeEntry
    | OpwEntry
    | DmhEntry
    | InsivumehEntry
    | DhmNpEntry
    | NeaEntry
    | RwbEntry
    | NbiEntry
    | ConaguaEntry
    | CkanEntry,
    Field(discriminator="protocol"),
]
SourceEntryAdapter: TypeAdapter[SourceEntry] = TypeAdapter(SourceEntry)
