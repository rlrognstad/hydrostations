# The source register's data model

This documents the *input* schema — how a source is declared in
`packages/hydrostations/src/hydrostations/register/sources/*.yaml` — not the
*output* schema every adapter emits (`Station`'s columns are documented in
[`packages/hydrostations/README.md`](../packages/hydrostations/README.md#schema)).

One YAML file = one source. Every file is validated at load time against the
pydantic models in `hydrostations.register.models`, discriminated by its
`protocol` field into one of twenty-eight entry types. `protocol` picks both the
adapter class that serves the source (`register/loader.py`'s
`_ADAPTER_CLASSES`) and the shape of that entry's protocol-specific config
block.

## Fields every source declares

`SourceEntryBase` — every entry type inherits these, regardless of protocol:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `source_id` | `str` | yes | The register key, e.g. `"bom"`. Becomes `Station.source`, lowercase by convention. |
| `name` | `str` | yes | Human-readable source name. |
| `operator` | `str` | yes | Who runs it, e.g. `"Australian Bureau of Meteorology"`. |
| `source_class` | `"agency" \| "research" \| "citizen"` | yes | Official service / academic compilation / volunteer network. No default — guessing wrong is worse than being forced to decide. |
| `endpoint` | `str` | yes | Base URL the adapter builds requests against. |
| `compartments` | `list[str]` | yes | Which of `COMPARTMENTS` (`Q GW P SM ET SW SNOW WQ`) this source reports. |
| `license` | `str` | yes | Free text; `"unspecified"` is a valid, meaningful value, not a placeholder to fill in later. |
| `redistribution_ok` | `bool` | no (`true`) | Whether raw records may be redistributed — a blunt boolean; check `license` for real conditions. |
| `coverage` | `list[[min_lon, min_lat, max_lon, max_lat]]` | yes | Coarse, hand-declared bounding box(es) — not derived from live data. |
| `live` | `bool` | no (`true`) | `false` for static-snapshot sources (SIEREM). |
| `skip_out_of_coverage` | `bool` | no (`false`) | Opt-in: skip fetching entirely when the query bbox can't intersect `coverage`. Only NWIS sets this, to dodge its own bbox-size API limit — coverage boxes are coarse, so this isn't applied by default. |
| `notes` | `str \| None` | no | Free text — real findings from live investigation belong here, not just aspirational docs. |

## The twenty-eight entry types

Every entry type adds one `Literal["..."]` protocol tag and, except for
`AmerifluxEntry`, `WqpEntry`, `DmhEntry`, `NeaEntry`, and `ConaguaEntry`, one nested config block carrying whatever
that protocol actually needs (`SieremEntry`'s, `PsmslEntry`'s, and
`OpwEntry`'s blocks are fully defaulted, so optional in YAML). Grouped by adapter family (mirrors
`hydrostations/adapters/{protocols,bespoke,bulk}/`):

```mermaid
classDiagram
    class SourceEntryBase {
        +source_id: str
        +source_class: str
        +compartments: list~str~
        +coverage: list
        +license: str
    }

    SourceEntryBase <|-- KiwisEntry
    SourceEntryBase <|-- WfsEntry
    SourceEntryBase <|-- ArcGisEntry
    SourceEntryBase <|-- OgcFeaturesEntry
    SourceEntryBase <|-- SocrataEntry
    SourceEntryBase <|-- GlobeEntry
    SourceEntryBase <|-- OpwEntry
    SourceEntryBase <|-- NwisEntry
    SourceEntryBase <|-- WiseEntry
    SourceEntryBase <|-- HubeauEntry
    SourceEntryBase <|-- SieremEntry
    SourceEntryBase <|-- NrfaEntry
    SourceEntryBase <|-- SnotelEntry
    SourceEntryBase <|-- CocorahsEntry
    SourceEntryBase <|-- GhcndEntry
    SourceEntryBase <|-- GrdcEntry
    SourceEntryBase <|-- IsmnEntry
    SourceEntryBase <|-- AmerifluxEntry
    SourceEntryBase <|-- WqpEntry
    SourceEntryBase <|-- PsmslEntry
    SourceEntryBase <|-- DmhEntry
    SourceEntryBase <|-- InsivumehEntry
    SourceEntryBase <|-- DhmNpEntry
    SourceEntryBase <|-- NeaEntry
    SourceEntryBase <|-- RwbEntry
    SourceEntryBase <|-- NbiEntry
    SourceEntryBase <|-- ConaguaEntry
    SourceEntryBase <|-- CkanEntry

    KiwisEntry --> KiwisConfig : kiwis
    WfsEntry --> WfsConfig : wfs
    ArcGisEntry --> ArcGisConfig : arcgis
    OgcFeaturesEntry --> OgcFeaturesConfig : ogc_features
    SocrataEntry --> SocrataConfig : socrata
    CkanEntry --> CkanConfig : ckan
    GlobeEntry --> GlobeConfig : globe
    OpwEntry --> OpwConfig : opw
    NwisEntry --> NwisConfig : nwis
    WiseEntry --> WiseConfig : wise
    HubeauEntry --> HubeauConfig : hubeau
    NrfaEntry --> NrfaConfig : nrfa
    SnotelEntry --> SnotelConfig : snotel
    CocorahsEntry --> CocorahsConfig : cocorahs
    GhcndEntry --> GhcndConfig : ghcnd
    GrdcEntry --> GrdcConfig : grdc
    IsmnEntry --> IsmnConfig : ismn
    PsmslEntry --> PsmslConfig : psmsl
    InsivumehEntry --> InsivumehConfig : insivumeh
    DhmNpEntry --> DhmNpConfig : dhm_np
    RwbEntry --> RwbConfig : rwb
    NbiEntry --> NbiConfig : nbi

    class KiwisEntry { protocol: "kiwis" }
    class WfsEntry { protocol: "wfs" }
    class ArcGisEntry { protocol: "arcgis_feature_server" }
    class OgcFeaturesEntry { protocol: "ogc_features" }
    class SocrataEntry { protocol: "socrata" }
    class GlobeEntry { protocol: "globe_api" }
    class OpwEntry { protocol: "opw_waterlevel" }
    class NwisEntry { protocol: "nwis_rdb" }
    class WiseEntry { protocol: "wise_discodata" }
    class HubeauEntry { protocol: "hubeau" }
    class DmhEntry { protocol: "dmh_emas" }
    class InsivumehEntry { protocol: "insivumeh_mixed" }
    class DhmNpEntry { protocol: "dhm_np_hydrology" }
    class NeaEntry { protocol: "nea_rainfall" }
    class RwbEntry { protocol: "rwb_waterportal" }
    class NbiEntry { protocol: "nbi_hydromet_markers" }
    class ConaguaEntry { protocol: "conagua_sivea" }
    class CkanEntry { protocol: "ckan_datastore" }
    class SieremEntry { protocol: "bulk_kml" }
    class NrfaEntry { protocol: "nrfa_ws" }
    class SnotelEntry { protocol: "snotel_awdb" }
    class CocorahsEntry { protocol: "cocorahs_export" }
    class GhcndEntry { protocol: "ghcnd_bulk" }
    class GrdcEntry { protocol: "grdc_ftp" }
    class IsmnEntry { protocol: "ismn_bulk" }
    class AmerifluxEntry { protocol: "ameriflux_bulk" }
    class WqpEntry { protocol: "wqp_station" }
    class PsmslEntry { protocol: "psmsl_filelist" }
```

### Protocol adapters (`adapters/protocols/`) — one class, many real agencies

These five are the point of the whole register design: a second agency on
the same standard is a new YAML file, never a new Python class -- `kiwis`
(**bom** + **waterinfo**), `arcgis_feature_server` (**hidroweb** +
**dga** + **lawa**), and `wfs` (**ggmn** + **ina** + **dinagua**) now
prove it in the register itself. `dga`, `ina`, `lawa`, and `dinagua` are
the harder cases: deployments that needed real config knobs added
(`output_format`/elevation/catchment/date fields for `dga`;
`cql_filter`/`variable_field` for `ina`; `outSR=4326`/id-stripping/
`extra_endpoints` for `lawa`, which also proves the design scales to a
source *federated* across independently hosted servers on the same
schema; `srsName=EPSG:4326`/`catchment_area_km2_field`/a per-compartment
*list* of collections for `dinagua`, whose GW compartment is assembled
from two different layers) rather than slotting in unchanged -- still a
register entry + a config-driven generalization, never a second adapter
class.

**`KiwisEntry`** (`protocol: kiwis`) — KISTERS KiWIS platform. Real users: **bom**, **waterinfo** (VMM Flanders).

| `kiwis.` field | Type | Meaning |
|---|---|---|
| `datasource` | `str` (`"0"`) | KiWIS datasource index. |
| `id_field` / `name_field` / `lat_field` / `lon_field` | `str` | Response field names — indexed by name, never by column position (a real BoM bug this fixed). |
| `return_fields` | `list[str]` | Requested fields — keep this to only what's actually read; unused fields have triggered real server-side 500s on BoM's backend. |
| `parameter_type_by_compartment` | `dict[str, str]` | e.g. `{Q: "Water Course Discharge"}`. |

**`WfsEntry`** (`protocol: wfs`) — OGC WFS 2.0. Real users: **ggmn**, **ina** (Argentina), **dinagua** (Uruguay) — `ina` is the one that needed `cql_filter`/`variable_field` added to this protocol: one shared layer (`estaciones_view`) covers Q/P/SW via a native type attribute instead of one layer per compartment. `dinagua` needed `srsName=EPSG:4326` (its GeoServer natively returns a projected CRS, not WGS84 — now requested unconditionally on every call, a no-op for GGMN/INA), `catchment_area_km2_field`, and a per-compartment *list* of collections (its GW compartment is assembled from two different layers: a handful of rows inside the same catalogue view used for Q, plus a much larger dedicated wells layer).

| `wfs.` field | Type | Meaning |
|---|---|---|
| `version` | `str` (`"2.0.0"`) | WFS version. |
| `page_size` | `int` (`1000`) | Page size for `startIndex`/`count` paging. |
| `sort_by` | `str \| None` | Workaround knob, not a spec requirement — some GeoServer deployments error on `startIndex` paging without an explicit sort (NPE on GGMN; INA and DINAGUA both name the cause directly, "cannot do natural order without a primary key"). |
| `collections` | `dict[compartment, WfsCollectionConfig \| list[WfsCollectionConfig]]` | Per-compartment `{type_name, id_field, name_field, start_field, end_field, cql_filter, variable_field, catchment_area_km2_field}`. `cql_filter`/`variable_field` are optional — GeoServer's `CQL_FILTER` attribute predicate and a native "type" field surfaced as `Station.variables`, for a shared layer split by attribute rather than by its own layer. `catchment_area_km2_field` is optional, mapped straight through when present. A compartment can map to a *list* of collections instead of one, fetched and concatenated — DINAGUA's GW needs two different layers. |

**`ArcGisEntry`** (`protocol: arcgis_feature_server`) — Esri Feature Server / MapServer REST. Real users: **hidroweb**, **dga** (Chile), **lawa** (New Zealand), **ohio_epa_wq**/**ohio_epa_gw**/**ohio_dams** (Ohio, three separate entries -- genuinely different ArcGIS services/schemas/operators, not one shared layer split by `where_by_compartment`). `dga` needed `output_format`/elevation/catchment/date support (its deployment has no `/FeatureServer` and no `geojson` output, confirmed live). `lawa` needed `outSR=4326` (one council's server natively returns a projected CRS, not WGS84), id/name stripping (fixed-width padded values on one council), `extra_endpoints` (the same layer/schema federated across one independently-hosted ArcGIS Server per region), and `first_obs_field_by_compartment` (its own `where_by_compartment` flags each start on a different date, confirmed live, so one flat `first_obs_field` for the whole source couldn't work). Ohio EPA's groundwater layer forced a fourth fix: results are now deduped by `source_id` (first occurrence wins) -- confirmed live, one well comes back as two otherwise-identical rows, not a pagination artifact. Two further Ohio findings needed no code at all, just a `where_by_compartment` clause: a null-location placeholder (2 of 315 wells share one bogus geometry point) and a sign-flip coordinate error (one of 17,218 WQ stations has a positive longitude) are both excluded server-side rather than "corrected".

| `arcgis.` field | Type | Meaning |
|---|---|---|
| `page_size` | `int` (`1000`) | `resultOffset`/`resultRecordCount` paging. |
| `id_field` / `name_field` | `str` | Response field names — values are stripped of surrounding whitespace. |
| `out_fields` | `list[str]` | Requested fields. |
| `where_by_compartment` | `dict[str, str]` | Per-compartment SQL `WHERE` clause. |
| `extra_endpoints` | `list[str]` (`[]`) | Additional full query URLs to fan the same query out across, for a source federated across independently-hosted-but-identically-shaped servers. `endpoint` stays the primary one. |
| `variable_field` | `str \| None` | Optional native-variable field (e.g. HidroWeb's `TipoEstacao`) — not every service has an equivalent. |
| `output_format` | `"geojson" \| "json"` (`"geojson"`) | `geojson` reads `properties`/`geometry.coordinates`; `json` (Esri's own shape, needed by DGA) reads `attributes`/`geometry.x`/`geometry.y`. |
| `elevation_field` / `catchment_area_field` | `str \| None` | Optional — mapped straight through when present. |
| `first_obs_field` / `last_obs_field` | `str \| None` | Optional period-of-record fields. |
| `first_obs_field_by_compartment` | `dict[compartment, str \| list[str]] \| None` | Optional override of `first_obs_field` for a source where the start date genuinely depends on the compartment (LAWA: each `where_by_compartment` flag has its own `*Start` field). A compartment can map to a list of fields instead of one — the earliest non-null date among them is used, for a compartment whose own where-clause ORs several flags together (LAWA's WQ). Falls back to `first_obs_field` for any compartment not listed. |
| `dates_are_epoch_ms` | `bool` (`false`) | Set when the date fields above are Esri JSON's native epoch-millisecond dates rather than ISO-8601; out-of-range values (DGA has a real year-9999 sentinel) are treated as null. |

**`OgcFeaturesEntry`** (`protocol: ogc_features`) — OGC API-Features. Real user: **eccc**.

| `ogc_features.` field | Type | Meaning |
|---|---|---|
| `page_size` | `int` (`500`) | `limit`/`offset` paging. |
| `collections` | `dict[compartment, OgcFeaturesCollectionConfig]` | Per-compartment `{collection, id_field, name_field}`. |

**`SocrataEntry`** (`protocol: socrata`) — Socrata SODA/SoQL open-data portals (`endpoint` is the portal domain). Real users: **ideam** (Colombia's datos.gov.co), **co_dwr_gw** (Colorado DWR groundwater wells, via data.colorado.gov). SoQL query with a `$where` `category in (...)` clause plus a numeric lat/lon bounding box, `$order`/`$limit`/`$offset` paging — real server-side spatial filtering, so a protocol adapter rather than bulk. `co_dwr_gw` forced three generalizations: `id_field` may be a dotted path into a nested JSON field, and `id_field_pattern` (a regex capture group) may extract the real id out of it -- confirmed live, neither of this dataset's obvious id fields (`locnum`, `well_name`) is actually unique per well, but a numeric id embedded in a URL inside a nested field is. `category_field`/`category_by_compartment` are now optional together, for a single-compartment dataset with no native category field to split on at all. `extra_where` is an optional static predicate always ANDed in, for excluding known-bad rows server-side -- confirmed live, a cluster of ~55 historical wells carry coordinates in Nebraska, nowhere near their own South Platte Basin naming.

| `socrata.` field | Type | Meaning |
|---|---|---|
| `dataset_id` | `str` | The Socrata "4x4" resource id, e.g. `hp9r-jxuu`. |
| `id_field` / `name_field` / `lat_field` / `lon_field` | `str` | Response field names (lat/lon numeric). |
| `elevation_field` / `first_obs_field` / `last_obs_field` | `str \| None` | Optional — mapped straight through when present. |
| `date_format` | `str \| None` | `strptime` pattern for the obs dates when not ISO-8601 (IDEAM's are `%d/%m/%Y`). |
| `category_field` | `str` | The native station-type field. |
| `category_by_compartment` | `dict[str, list[str]]` | Which `category_field` values feed each compartment. |
| `page_size` | `int` (`1000`) | `$limit`/`$offset` page size. |

### Bespoke adapters (`adapters/bespoke/`) — hand-written, no second known user

**`NwisEntry`** (`protocol: nwis_rdb`) — USGS RDB tab-delimited. Real user: **nwis**.
`nwis.site_type_by_compartment` / `nwis.param_code_by_compartment`: `dict[str, str]`. A
`param_code_by_compartment` value may be a comma-separated list of codes (NWIS accepts
it verbatim, and `variables` splits it back out) — `SW` uses this for the lake/reservoir
water-surface-elevation family plus storage.

**`WiseEntry`** (`protocol: wise_discodata`) — EEA DiscoData SQL-over-HTTP. Real user: **wise**.
`wise.table` (`str`), `wise.page_size` (`int`, `5000`), `wise.zone_types_by_compartment` (`dict[str, list[str]]`).

**`HubeauEntry`** (`protocol: hubeau`) — France's Hub'Eau REST platform. Real user: **hubeau**.
`hubeau.page_size` (`int`, `1000`), `hubeau.compartments`: `dict[compartment, HubeauCompartmentConfig]` —
`{path, id_field, name_field, lon_field, lat_field, first_obs_field, last_obs_field}`, since Q and GW are
genuinely different sub-APIs under one platform.

**`GlobeEntry`** (`protocol: globe_api`) — the GLOBE Program's citizen-science measurement search API (`api.globe.gov/search/v1`). Real user: **globe**. No station endpoint: "stations" are measurements aggregated to their `siteId`. `globe.protocols_by_compartment` (`dict[compartment, list[str]]`) maps GLOBE protocol API-names to compartments; `globe.start_date` (`str`, `2019-01-01`) bounds how far back to look and floors `first_obs`; `globe.page_size` (`int`, `5000`). The backend is Elasticsearch with a 10,000-row window, so the adapter walks the date range with adaptive halving — a global (no-`bbox`) fetch is the slowest source in the register; a `bbox` query uses the API's `/lat/lon/` endpoint and is light.

**`WqpEntry`** (`protocol: wqp_station`) — USGS/EPA/NWQMC Water Quality Portal Station search (CSV over HTTP). Real user: **wqp**. No config block (like `AmerifluxEntry`): one compartment (`WQ`), one endpoint, no per-compartment split. First `WQ` source — the last compartment in `COMPARTMENTS` that had no source. Bespoke, not bulk, because it has a real server-side `bBox` filter; but it has no pagination and no bbox-size cap, and a call with no bbox fans out to one request per declared coverage box (the service rejects an unfiltered query). `elevation_m` is filled from `VerticalMeasure` (feet converted to metres); `skip_out_of_coverage: true`, as for NWIS.

### Bulk adapters (`adapters/bulk/`) — no server-side spatial filter

Fetch everything (a static file, or a live endpoint that ignores spatial
params), filter client-side via `BulkFileAdapter._filter_by_bbox()`.

**`SieremEntry`** (`protocol: bulk_kml`) — SIEREM's static KML tree: a master index (`SieremGoogleBassin.kml`) of `<NetworkLink>` hrefs to per-basin, per-station-type placemark files. Real user: **sierem** (first African source). `sierem.index_kml` (`str`) and `sierem.type_by_compartment` (`dict[compartment, list[str]]` of filename type tokens, defaults to `{Q: [HYDRO], P: [PLUVI, PLGRA]}`) — the whole block is optional since both are defaulted. `live` defaults to `false` here specifically: a genuine dated snapshot, not a live-but-unfiltered endpoint.

**`NrfaEntry`** (`protocol: nrfa_ws`) — UK NRFA, live but `station=*` always returns everything. Real user: **nrfa**.
`nrfa.id_field` / `name_field` / `lon_field` / `lat_field` (defaulted), `nrfa.fields`: `list[str]` (requested response fields).

**`SnotelEntry`** (`protocol: snotel_awdb`) — USDA AWDB REST, no true spatial filter but a real network wildcard. Real user: **snotel**.
`snotel.network_code_by_compartment`: `dict[str, str]`, e.g. `{SNOW: SNTL, SM: SCAN}`.

**`CocorahsEntry`** (`protocol: cocorahs_export`) — CoCoRaHS's anonymous XML export, no bbox and no "all states" mode. Real user: **cocorahs**.
`cocorahs.states`: `list[str]` — the jurisdiction list to iterate (one HTTP request per state; there's no other way to assemble the full inventory).

**`GhcndEntry`** (`protocol: ghcnd_bulk`) — GHCN-Daily's two anonymous fixed-width text files on public S3, no spatial filter at all. Real user: **ghcnd**.
`ghcnd.stations_path` / `inventory_path`: `str` (filenames on the S3 bucket). `ghcnd.element_by_compartment`: `dict[compartment, list[str]]`, e.g. `{P: [PRCP]}` — a station is included in a compartment if the inventory lists any of its configured element codes.

**`GrdcEntry`** (`protocol: grdc_ftp`) — GRDC's station catalogue, served anonymously over FTP (not HTTP — the only adapter fetching this way; `endpoint` is an `ftp://` URL). Real user: **grdc**. First entry with `redistribution_ok: false` — the documented web portal for the discharge series themselves requires a signed Declaration of the Data User, but the catalogue is a genuinely separate, open path. `grdc.xlsx_member`: `str` (the zip's internal filename, defaults to `GRDC_Stations.xlsx`).

**`IsmnEntry`** (`protocol: ismn_bulk`) — the public JSON backing ismn.earth's own interactive data-viewer map, not the documented registration-gated download portal (which is for the sensor series, not fetched by this library for any source yet). Real user: **ismn**. `ismn.variable_by_compartment`: `dict[compartment, list[str]]`, e.g. `{SM: [soil moisture], SNOW: [snow depth, snow water equivalent]}` — a station is included in a compartment if its free-text `variableText` matches any configured label, and can produce one record per matching compartment.

**`AmerifluxEntry`** (`protocol: ameriflux_bulk`) — no config block (nothing protocol-specific to declare). Real user: **ameriflux**. First `ET` source; also the first adapter whose `license`/`redistribution_ok` vary per-record (a real CC BY 4.0 vs. "Legacy" data-policy split across its own site list) rather than copying the register entry's value onto every row.

**`PsmslEntry`** (`protocol: psmsl_filelist`) — the Permanent Service for Mean Sea Level's per-dataset `filelist.txt` (semicolon-separated station list, anonymous HTTP). Real user: **psmsl**. `psmsl.filelist_path`: `str`, defaults to `met.monthly.data/filelist.txt` (PSMSL's full Metric holdings); set it to `rlr.monthly.data/filelist.txt` for the QC'd RLR subset. The whole block is optional since every field is defaulted. First global `SW` source (coastal tide gauges) — distinct from NWIS's inland-lake/reservoir `SW`.

**`OpwEntry`** (`protocol: opw_waterlevel`) — Ireland's waterlevel.ie: two pre-generated GeoJSON endpoints (a station catalogue and a latest-readings feed, joined client-side for `last_obs`), no query params. Real user: **opw**. `opw.redistribution_ref_max`: `int` (`41000`) — the register entry's own `redistribution_ok` is the default, but a handful of real stations with a ref outside `1..redistribution_ref_max` get `False` per-record, same pattern as `AmerifluxEntry`. The whole block is optional since the one field is defaulted. First Irish source.

**`DmhEntry`** (`protocol: dmh_emas`) — no config block (nothing protocol-specific to declare), same reasoning as `AmerifluxEntry`. Real user: **dmh** (Paraguay's Dirección de Meteorología e Hidrología). One flat JSON object (`emas/data.json`) keyed by station code, bundling metadata and the latest observation together, no query params. First source where the *other* real network on the same site (river-level gauges) was investigated and deliberately left unmapped rather than built, because it has no coordinates anywhere on the site to build a `Station` record from.

**`InsivumehEntry`** (`protocol: insivumeh_mixed`) — Real user: **insivumeh** (Guatemala). `insivumeh.hydro_kml_url` (`str`): a public Google My Maps KML export, Q, 68 real river-gauge stations mixed with basin-outline polygons (skipped). `insivumeh.automatic_stations_url` (`str`): a static server-rendered Folium page, P, 216 automatic weather stations whose popups are embedded as base64 `data:` iframes with no shared id to join against their marker -- pairing is positional (each marker immediately followed by its own popup in document order). First source with two genuinely different compartments on two genuinely different wire formats under one register entry, one fetch path per compartment inside the same adapter.

**`DhmNpEntry`** (`protocol: dhm_np_hydrology`) — Real user: **dhm_np** (Nepal, first Asian source). `dhm_np.table_url` (`str`): a CodeIgniter AJAX endpoint returning the full real-time river-watch station list in one call, but with no coordinates. `dhm_np.detail_url_template` (`str`, `{id}` placeholder): each station's own detail page, the only place coordinates/elevation exist -- one extra request per station (334, confirmed live), the slowest source in the register alongside SIEREM/CoCoRaHS.

**`NeaEntry`** (`protocol: nea_rainfall`) — no config block, same reasoning as `AmerifluxEntry`/`DmhEntry`. Real user: **nea** (Singapore's National Environment Agency, via data.gov.sg's real-time API gateway). One flat JSON call (`v2/real-time/api/rainfall`) returns both the full station list (with real lat/lon already attached -- no detail-page join needed, unlike `dhm_np`) and a single latest-reading timestamp per station, no query params. Second source (after `dmh_emas`) where a national meteorological P network is registered through its own site's open API rather than the hydrological agency's.

**`RwbEntry`** (`protocol: rwb_waterportal`) — Real user: **rwb** (Rwanda Water Resources Board, first live African source -- SIEREM's static KML snapshot is the only other African entry). `rwb.station_list_url_by_compartment` (`dict[compartment, str]`): two Drupal dashboard pages, one per compartment, each server-rendering one radio-button `value` per station holding its AQUARIUS Time-Series identifier -- no separate catalogue endpoint exists. `rwb.detail_url_template` (`str`, `{series_id}` placeholder): a Drupal AJAX proxy to AQUARIUS that returns both real station metadata (lat/lon/elevation/a period-of-record start date) and recent readings in the same call -- lighter than `dhm_np`'s two-request-per-station design.

**`NbiEntry`** (`protocol: nbi_hydromet_markers`) — Real user: **nbi** (Nile Basin Initiative, a 10-country intergovernmental partnership). `nbi.page_url` (`str`): one Drupal page that server-renders the *entire* regional station set as a literal `var markers = [...]` JSON array baked into the page's own HTML -- no per-station request needed at all, the lightest embedded-JSON source in the register. Each marker's own `url` points to a login-gated DataSight Cloud portal for the actual time-series values, so `first_obs`/`last_obs` stay null; only the public catalogue (name/coordinates/sensor type/station type) is reachable without an account.

**`ConaguaEntry`** (`protocol: conagua_sivea`) — no config block, same reasoning as `AmerifluxEntry`/`DmhEntry`/`NeaEntry`/`OpwEntry`. Real user: **conagua** (Mexico's SMN, part of CONAGUA). Two fixed endpoint suffixes of `endpoint`: a station catalogue and a live per-variable reading feed, joined client-side -- same two-endpoint-join shape as `OpwEntry`, except here the catalogue's own date field turned out to be stale/untrustworthy (confirmed live), so `last_obs` comes only from the live feed join, never the catalogue. CONAGUA's own hydrometric/dam system is confirmed live but WAF-blocked -- Q and SW stay unmapped for this source as a result.

**`CkanEntry`** (`protocol: ckan_datastore`) — CKAN Datastore (`api/3/action/datastore_search`), a common government open-data-portal platform. Real user: **conagua_sih** (Mexico's national open-data portal, datos.gob.mx -- the path into CONAGUA's hydrometric/dam/groundwater data after the live SINA system proved WAF-blocked). `ckan.page_size` (`int`, `5000`), `ckan.compartments`: `dict[compartment, CkanCompartmentConfig]` -- `{resource_id, id_field, name_field, lat_field, lon_field, elevation_field, year_value_field_pattern}`, since a CKAN portal commonly publishes each compartment as a genuinely separate resource with no shared parent query, unlike `SocrataEntry`'s one-dataset-split-by-category shape. `year_value_field_pattern` is optional -- a regex with one capture group for the year, for a resource with no single current-value field at all, just one column per year (CONAGUA's groundwater-well network, confirmed live: a sparse annual survey, `pne_1996`..`pne_2025`) -- used only to derive `first_obs`/`last_obs` from whichever of a row's own columns are non-null, never read as the reading's own value. Bulk, not protocol, because this deployment's SQL query action (`datastore_search_sql`, which could otherwise support real server-side bbox filtering Socrata-style) is confirmed live disabled, a common CKAN default. Confirmed live: this deployment 403s httpx's own default `User-Agent` but accepts a plain browser-looking one -- a fixed header is sent on every request.

## Worked example

`register/sources/eccc.yaml` — a full `OgcFeaturesEntry`:

```yaml
source_id: eccc
name: Water Survey of Canada Hydrometric Network
operator: Environment and Climate Change Canada (ECCC)
source_class: agency
protocol: ogc_features
endpoint: https://api.weather.gc.ca/collections
license: "Open Government Licence - Canada"
redistribution_ok: true
compartments: [Q]
coverage:
  - [-141.0, 41.0, -52.0, 83.5]  # Canada, mainland + Arctic archipelago
ogc_features:
  page_size: 500
  collections:
    Q:
      collection: hydrometric-stations
      id_field: STATION_NUMBER
      name_field: STATION_NAME
```

## Adding a new source

Start from [`docs/new-source-template.yaml`](new-source-template.yaml) —
a blank copy of every `SourceEntryBase` field, commented. PRs adding a
new source are very welcome; see
[`packages/hydrostations/README.md`](../packages/hydrostations/README.md#adding-a-source)
for the overall workflow.

1. **Same protocol as an existing entry?** Just write a new YAML file — no
   Python changes. This is the whole point of the protocol-adapter design.
2. **New protocol?** Add an `Entry`/`Config` pair to `register/models.py`
   (append to the `SourceEntry` union), write the adapter class under
   `adapters/protocols|bespoke|bulk/`, and register it in
   `loader.py`'s `_ADAPTER_CLASSES`.
3. **Never trust a design doc's guess about a source's real access model
   (auth, spatial filtering, pagination shape) — verify live before writing
   the config.** Every source in this register has at least one real finding
   in its `notes` field that contradicted an initial assumption; that's the
   norm, not the exception.
