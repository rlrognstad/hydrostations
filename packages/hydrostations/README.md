# hydrostations

A unified station-catalog client for hydrological networks. One API over
multiple networks (USGS NWIS, BoM Water Data Online, and more to come),
returning a normalized GeoDataFrame with provenance.

```python
from hydrostations import get_stations

stations = get_stations(basin="niger", compartment="Q")
# -> GeoDataFrame: canonical_id, source, source_id, source_class, name,
#    geometry, compartment, variables, first_obs, last_obs, wsi, license,
#    redistribution_ok, raw, retrieved_at, and more -- see Schema below
```

## Status

Early scaffold. Implemented adapters: **NWIS** (USGS, Q + GW + lake/reservoir
SW), **BoM** (Australia),
**GGMN** (IGRAC, global groundwater), **WISE** (EEA, Europe), **HidroWeb**
(ANA, Brazil), **ECCC** (Water Survey of Canada), **Hub'Eau** (France, Q+GW),
**NRFA** (UK National River Flow Archive), **SNOTEL/SCAN** (USDA NRCS, first
real SNOW + SM sources), **CoCoRaHS** (US + PR/USVI/Guam volunteer network, P + SNOW),
**GHCN-Daily** (NOAA/NCEI, global precipitation), **GRDC** (Global Runoff
Data Centre, global streamflow catalogue, first `redistribution_ok: false`
source), **ISMN** (International Soil Moisture Network, global SM + P +
SNOW), **AmeriFlux** (Americas, first `ET` source, first per-record
`license`/`redistribution_ok`), **Water Quality Portal** (USGS/EPA/NWQMC
joint aggregator, US, first `WQ` source — the last compartment that had
no source), **PSMSL** (Permanent Service for Mean Sea Level, global
coastal tide gauges — first global `SW` source), **SIEREM** (HydroSciences
Montpellier — first African source: Q + P from ~276 static per-basin KML
files, `live: false`), **IDEAM** (Colombia's national hydro-met agency, Q +
P — first `socrata` protocol adapter, first South American source outside
Brazil), **waterinfo.be** (VMM, Flanders — Q + P + GW; the second `kiwis`
protocol user, first non-BoM validation of that adapter), **GLOBE
Program** (global citizen-science schools network — WQ + SM + SNOW; the
second `citizen` source and the first with citizen-class water quality),
**waterlevel.ie / OPW** (Ireland, Q — first Irish source; a handful of
real stations outside the network's republishable ref range get
`redistribution_ok: False` per-record, the second source after AmeriFlux
to vary that per row), **DGA** (Chile, Q + GW + P + WQ + SNOW + SW — second
`arcgis_feature_server` user, the one that needed Esri-JSON output
support, elevation/catchment-area fields, and epoch-ms dates added to
that protocol; GW is its "Control de Nivel" station type, confirmed
live via a well/noria-tagged `LUGAR` field after an earlier pass had
wrongly assumed this layer had no groundwater), **INA** (Argentina, Q + P + SW — second `wfs` protocol
user, one shared layer split by a native type field via new
`cql_filter`/`variable_field` support), **LAWA** (New Zealand, Q + GW +
P + WQ — third `arcgis_feature_server` user, federated across
independently-hosted regional-council servers via new `extra_endpoints`
support; only 2 of 16 councils wired up so far), **DINAGUA** (Uruguay,
Q + GW — third `wfs` protocol user, the one that needed `srsName`
reprojection and `catchment_area_km2_field` support, plus a new
"a compartment can be a list of collections" shape so its GW
compartment can be assembled from two different layers), **DMH**
(Paraguay, P — a clean no-auth JSON endpoint for its automatic
weather-station network; its river-level network has no usable
coordinates anywhere on the site and is deliberately left unmapped),
**INSIVUMEH** (Guatemala, Q + P — two genuinely different real networks
on two genuinely different wire formats: a public Google My Maps KML
export for 68 river-gauge stations, and a static Folium page whose 216
automatic-station popups are embedded as base64 `data:` iframes rather
than plain HTML), **DHM** (Nepal, Q — first Asian source; 314 of 334 real-time
river-level stations, joined from a CodeIgniter AJAX endpoint (the
station list) and each station's own detail page (the only place
coordinates exist) -- the other 20 are decommissioned/duplicate/
manual-only rows with no resolvable lat/lon, skipped like any other
null-location station, the slowest source in the register alongside
SIEREM/CoCoRaHS). **NEA** (Singapore's National Environment Agency, P
— 91 real-time rainfall stations via data.gov.sg's open API gateway,
real lat/lon attached to every station in one call, no detail-page
join needed). **RWB** (Rwanda Water Resources Board, Q + GW — first
live African source, SIEREM's static KML snapshot being the only
other African entry; two Drupal dashboard pages scraped for a per-
station AQUARIUS Time-Series identifier, then one proxied AJAX call
per station resolves both metadata and recent readings). **NBI** (Nile
Basin Initiative, Q + SW — a 10-country intergovernmental partnership
whose regional monitoring-network page server-renders the *entire*
74-station set as one embedded JSON array, no per-station request at
all; real-time values themselves sit behind a separate login-gated
portal, so `first_obs`/`last_obs` are null here, catalogue only).
**CONAGUA/SMN** (Mexico, P — the hydrological/dam side of Mexico's
water commission is confirmed live but WAF-blocked; its meteorological
service runs a separate, open tool joining a 233-station catalogue
against a live per-variable reading feed for a real `last_obs`, since
the catalogue's own date field turned out to be stale/untrustworthy).
**CONAGUA — SIH** (Mexico, Q + SW + GW — found after SINA's own WAF
proved impassable: the same agency's hydrometric-station, dam, and
groundwater-well catalogues turn out to be published separately on
Mexico's national open-data portal, datos.gob.mx, a CKAN instance —
first `ckan_datastore` protocol user, 1,188 streamflow stations + 210
dams (catalogue only, no period-of-record fields) + 19,600
groundwater wells (a sparse annual survey, one column per year rather
than a single reading field, reduced to first_obs/last_obs)).
**Ohio EPA / HydroVIEW** (three entries, fourth real `arcgis_feature_server`
deployment: **ohio_epa_wq** (17,217 surface-water stations),
**ohio_epa_gw** (312 groundwater wells), and **ohio_dams** (3,340 dams,
via Ohio University's HydroVIEW app rather than Ohio EPA itself,
confirmed to use a genuinely different ArcGIS org) — genuinely
different services/schemas, so three entries rather than one;
forced a protocol-level exact-duplicate-row dedup, confirmed live on
the groundwater layer). **Colorado DWR** (co_dwr_gw, GW — 23,033
groundwater wells, second `socrata` protocol user after IDEAM; forced
`id_field_pattern`/dotted-path field lookup, since neither of the
dataset's obvious id fields turns out to be unique per well, and
optional `category_field`/`category_by_compartment`/`extra_where`,
since this single-compartment dataset needed no category split but
did need one real geocoding-error cluster excluded server-side).
Every registered source now has a working adapter.

Worth knowing: GGMN, WISE, HidroWeb, and SIEREM were *all* stubbed as
"blocked" in the original design doc, and live investigation found each
assumption outdated -- GGMN's MOU only governs data contributors, WISE has
a real queryable SQL API, HidroWeb's station inventory (as opposed to its
time-series download) needs no auth at all, and SIEREM's Google-Earth
layer is a machine-readable KML tree. Re-check a "blocked" source's real
access model before trusting an old note as current.

`hydrostations.lookup_coverage(polygon)` answers "which networks and
compartments are declared to cover this area" using each adapter's own
coarse, hand-declared coverage bboxes -- no live API calls, no station
counts:

```python
from hydrostations import lookup_coverage
from shapely.geometry import box

lookup_coverage(box(4.0, 50.0, 7.0, 54.0))
# -> {"wise": ["Q", "GW", "SW"], "ggmn": ["GW"]}
```

`basin=` resolution is a small name-to-bounding-box lookup
(`hydrostations.basins`) used only to pre-filter adapter API queries -- the
bboxes are real HydroBASINS-derived bounds, not hand-drawn. Pass a box
directly instead with `bbox=` -- a `(min_lon, min_lat, max_lon, max_lat)`
sequence in WGS84 degrees (the same order every register entry's own
`coverage` field uses) or a `hydrostations.adapters.base.BBox`:

```python
stations = get_stations(bbox=(2.0, 48.5, 2.6, 49.0), compartment="Q")
```

`basin=` and `bbox=` are mutually exclusive -- passing both raises rather
than guessing which one should win. For actually
assigning each station to a basin/H3 cell, use
[`hydrocrosswalk.assign_crosswalk()`](../hydrocrosswalk/) on this package's
output:

```python
from hydrostations import get_stations
from hydrocrosswalk import assign_crosswalk

stations = get_stations(source="nwis", compartment="Q")
enriched = assign_crosswalk(
    stations, h3_resolution=6, region="na", hydrobasins_level=4, countries=["USA"]
)
# -> adds h3_cell, hybas_id, pfaf_id, and geoBoundaries admin fields
```

The two packages don't depend on each other -- `hydrostations` stays free of
`hydrocrosswalk`'s heavier geospatial dependencies, and `assign_crosswalk()`
works on any GeoDataFrame of points, not just this package's output.

## Adding a source

New sources are very welcome — a PR adding one `register/sources/*.yaml`
file (plus an adapter test) is the single most useful contribution this
project can get. Start from
[`docs/new-source-template.yaml`](../../docs/new-source-template.yaml), a
blank, heavily-commented copy of every field an entry needs.

1. **Verify live first.** Find the real API/export your source's own
   public map or dashboard actually calls — confirmed live, not guessed
   from a vendor's generic docs page. Nearly every source already in
   this register has at least one real finding in its own `notes` field
   that contradicted an initial assumption; that's the norm here, not
   the exception.
2. **Reuse a protocol if you can.** If the source speaks KiWIS, WFS,
   ArcGIS Feature Server, OGC API-Features, or Socrata, it's a new YAML
   file only — no Python code. See
   [`docs/source-register-schema.md`](../../docs/source-register-schema.md)
   for exactly what each protocol's config block needs, and a full
   worked example.
3. **New protocol?** Add an `Entry`/`Config` pair to
   `register/models.py`, write the adapter class under
   `adapters/{protocols,bespoke,bulk}/`, and register it in
   `loader.py`'s `_ADAPTER_CLASSES` — same doc walks through this too.

Either way, a new entry needs its own adapter test
(`tests/adapters/.../test_<source>.py`), and `uv run pytest` plus
`uv run ruff check .` should both stay clean before opening a PR.

## Development

This project uses [uv](https://docs.astral.sh/uv/) for environment and
dependency management.

```bash
uv sync              # create the venv and install dependencies
uv run pytest        # run tests
uv run ruff check .  # lint
```

## Schema

Every adapter returns a GeoDataFrame with the same columns:

| Column | Meaning |
|---|---|
| `canonical_id` | `f"{source}:{source_id}"` -- provisional, not deduplicated across sources |
| `source` | Register source id, e.g. `"nwis"`, `"bom"` (lowercase) |
| `source_id` | Source-native station identifier |
| `source_class` | `agency` (official hydrological/met service) / `research` (academic compilation or observatory, e.g. GGMN, SIEREM) / `citizen` (volunteer network, e.g. CoCoRaHS) |
| `name` | Station name |
| `geometry` | Point location (EPSG:4326) |
| `compartment` | `Q` (streamflow) / `GW` (groundwater) / `P` (precipitation) / `SM` (soil moisture) / `ET` (evapotranspiration) / `SW` (surface water: lakes, reservoirs, coastal) / `SNOW` / `WQ` (water quality) |
| `variables` | Native parameter code/type strings available at this station (not a canonical vocabulary yet) |
| `elevation_m` | Populated by NRFA, SNOTEL/SCAN, GRDC (where not `-999`-sentinel missing), AmeriFlux, the Water Quality Portal (from `VerticalMeasure`, feet converted to metres), and DGA; null elsewhere |
| `catchment_area_km2` | Populated by NRFA, GRDC (where not `-999`-sentinel missing), and DGA; null elsewhere |
| `positional_uncertainty_m` / `reporting_interval` | Real fields, currently null for every adapter -- placeholders |
| `first_obs` / `last_obs` | Period of record, where available |
| `wsi` | WIGOS Station Identifier, where a crosswalk exists |
| `license` | Source data license |
| `redistribution_ok` | Whether raw records from this source may be redistributed |
| `retrieved_at` | Timestamp this record was fetched (stamped once per `get_stations()` call) |
| `raw` | Untouched native record as returned by the source (dict) |

Sources are driven by a YAML register (`hydrostations/register/sources/*.yaml`), validated
against pydantic models in `hydrostations.register`, and grouped by protocol under
`hydrostations.adapters.protocols` (KiWIS, WFS, ArcGIS Feature Server, OGC API-Features, Socrata --
shared adapter classes, config-only per source), `hydrostations.adapters.bespoke` (NWIS, WISE,
Hub'Eau, Water Quality Portal, GLOBE -- hand-written fetch logic, no second known user of any of these), and
`hydrostations.adapters.bulk` (SIEREM, NRFA, SNOTEL/SCAN, CoCoRaHS, GHCN-Daily, GRDC, ISMN,
AmeriFlux, PSMSL, OPW -- sources with no server-side spatial filter, whether a static file snapshot, a live
fetch-everything endpoint, or a live fetch-per-jurisdiction endpoint).

`redistribution_ok` exists because not every source permits it -- GRDC is
the first `False` case, since its discharge series require a signed
Declaration of the Data User and prohibit redistribution (only its station
catalogue, fetched anonymously over FTP, is reachable here) — code that consumes
`hydrostations` output should check this flag before caching or
re-publishing raw records. It's a blunt boolean, though: GGMN's real license
is CC BY-NC-SA 4.0 (non-commercial, share-alike), which doesn't fit a plain
yes/no -- `redistribution_ok=True` there because redistribution genuinely is
allowed, but check the `license` string for the actual conditions before
relying on it commercially. AmeriFlux goes a step further -- its 837 sites
split across two real data policies (CC BY 4.0 vs. an older "Legacy" policy
requiring PI approval), so it's the first adapter to set `license`/
`redistribution_ok` per-record rather than copying one value from the
register entry onto every row.
