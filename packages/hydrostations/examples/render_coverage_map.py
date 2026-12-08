"""Render a world map of declared network/compartment coverage.

Pulls directly from hydrostations' own adapter registry -- each adapter's
`coverage` bboxes, `compartments`, and `license` -- and writes a single
self-contained interactive HTML map. No live station data, no external
requests to build it: this shows the same static declaration
`hydrostations.lookup_coverage()` uses, just as a picture instead of a
lookup. Whether each adapter is actually wired up (vs. a stub) is checked
live with one small, remote-ocean probe request per adapter, so that part
does need network access.

Each source's declared coverage is rendered as a real country/continent
shape, not the raw rectangle -- but always *clipped to that source's own
declared bbox(es)*, never beyond it. A raw country polygon can include
far-flung territory a source never actually claims (confirmed live:
Natural Earth's "France" polygon includes French Guiana, ~7,000km from
Hub'Eau's real mainland-only coverage box) -- clipping to the declared
box first means the rendered shape can only ever be as accurate or *more*
precise than the box, never less, and never overstates it. Every current
regional source has a `_SOURCE_REGION_MATCH` entry (a sub-national one
like `waterinfo`'s Flanders-only bbox still renders correctly: it's
clipped down from the whole country); a future regional source with no
good country/continent match falls back to the plain rectangle.

This is meant to need almost no editing as adapters are added: any new
adapter's `coverage`/`compartments`, and its color (see
`_assign_colors()`), are picked up automatically from the registry. You
may want to add a `_SOURCE_REGION_MATCH` entry for a real-shape outline.

Projected with Equal Earth (Savric, Jenny & Jenny, 2018), not Plate
Carree -- an equal-area projection, so a source's true land area isn't
visually distorted by latitude the way Mercator-family (and Plate
Carree, mildly) projections do. All projection happens in Python
(`project_point`); the page itself only ever draws already-projected
points, same as every rings/graticule/label value already handed to it.

Run:
    uv run --package hydrostations python examples/render_coverage_map.py
"""

from __future__ import annotations

import colorsys
import json
import math
from pathlib import Path

import geopandas as gpd
import httpx
from shapely.geometry import box as shapely_box
from shapely.ops import unary_union

from hydrostations.adapters.base import BBox
from hydrostations.core import _default_registry
from hydrostations.exceptions import AdapterNotImplementedError

SVG_WIDTH = 1000
SVG_HEIGHT = 500  # 2:1 for a full -180..180 x -90..90 Plate Carree world map

# Natural Earth 110m countries (public domain, no attribution required) --
# also the source of the real per-source coverage shapes, not just the
# backdrop, so this is fetched as a GeoDataFrame (ADM0_A3/CONTINENT kept)
# rather than pre-simplified rings.
_WORLD_OUTLINE_URL = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
    "master/geojson/ne_110m_admin_0_countries.geojson"
)
_WORLD_OUTLINE_SIMPLIFY_TOLERANCE = 0.2  # degrees
_COVERAGE_SIMPLIFY_TOLERANCE = 0.05  # finer than the backdrop -- these are the real subject

# A bbox picked to be almost certainly station-free for every current and
# future network (open Pacific, far from any coastline) -- used only to
# check, live, whether an adapter is wired up or still a stub. Small enough
# to be fast and to never trip a real API's bbox-size limit.
_PROBE_BBOX = BBox(min_lon=-140.0, min_lat=10.0, max_lon=-139.999, max_lat=10.001)

# Fixed hues from the dataviz palette's original validated 8-hue pass --
# never reassign one of these, and never reuse a hue for a new network.
# GGMN doesn't need a slot: coverage spanning the full globe is
# auto-detected below and rendered as a neutral background wash instead of
# competing for a hue.
NETWORK_COLOR_SLOTS: dict[str, str] = {
    "nwis": "#2a78d6",  # slot 1 blue
    "bom": "#008300",  # slot 2 green
    "wise": "#e87ba4",  # slot 3 magenta
    "hidroweb": "#eda100",  # slot 4 yellow
    "sierem": "#1baf7a",  # slot 5 aqua
    "eccc": "#eb6834",  # slot 6 orange
    "hubeau": "#4a3aa7",  # slot 7 violet
    "nrfa": "#e34948",  # slot 8 red
}

# Every other regional network gets a color generated here rather than the
# flat muted fallback this map used to show past the original 8 -- real
# problem, confirmed visually: as the register grew past 20 sources, most
# of the map (dga/ina/lawa/dinagua/dmh/ideam/waterinfo/opw/ameriflux/
# cocorahs/snotel/wqp, at last count) rendered as indistinguishable gray.
# The 8 fixed hues above carve the wheel into several leftover arcs of
# very different sizes (one pair ~80-90deg wide, several under 40deg) --
# generated colors are spread *evenly across that leftover arc length*,
# not just dropped into whichever gap a naive sequential search hits
# first, or every new network ends up crammed into the two biggest gaps
# while the smaller ones go unused (confirmed by hand: that was this
# approach's first draft). `_MIN_HUE_GAP_DEGREES` keeps every generated
# hue at least that far from each of the 8 fixed ones; small enough that
# most of the wheel stays available even with all 8 slots excluded.
# Assignment is by sorted source_id, not registry order, so a given
# source's color stays stable release to release regardless of what else
# gets added or removed.
_MIN_HUE_GAP_DEGREES = 10


def _hex_to_hue(hex_color: str) -> float:
    r, g, b = (int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(r, g, b)[0] * 360


def _available_hue_ranges(avoid_hues: list[float], gap: float) -> list[tuple[float, float]]:
    """[start, end) hue ranges covering 0..360 that stay `gap` degrees from
    every hue in `avoid_hues`, merging overlapping exclusion bands (and
    ones that wrap past 0/360) before taking the complement."""
    excluded = []
    for h in avoid_hues:
        lo, hi = h - gap, h + gap
        if lo < 0:
            excluded.append((0.0, hi))
            excluded.append((360 + lo, 360.0))
        elif hi > 360:
            excluded.append((lo, 360.0))
            excluded.append((0.0, hi - 360))
        else:
            excluded.append((lo, hi))
    excluded.sort()

    merged: list[list[float]] = []
    for lo, hi in excluded:
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])

    available = []
    cursor = 0.0
    for lo, hi in merged:
        if lo > cursor:
            available.append((cursor, lo))
        cursor = max(cursor, hi)
    if cursor < 360:
        available.append((cursor, 360.0))
    return available or [(0.0, 360.0)]


def _generate_extended_palette(n: int, avoid_hues: list[float]) -> list[str]:
    if n == 0:
        return []
    ranges = _available_hue_ranges(avoid_hues, _MIN_HUE_GAP_DEGREES)
    total = sum(hi - lo for lo, hi in ranges)
    step = total / n

    colors = []
    for i in range(n):
        offset = (i + 0.5) * step
        for lo, hi in ranges:
            width = hi - lo
            if offset <= width:
                hue = lo + offset
                break
            offset -= width
        else:
            hue = ranges[-1][1]
        r, g, b = colorsys.hls_to_rgb(hue / 360, 0.52, 0.55)
        colors.append(f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}")
    return colors


def _assign_colors(regional_source_ids: list[str]) -> dict[str, str]:
    """`NETWORK_COLOR_SLOTS` plus a generated color for every other source."""
    colors = dict(NETWORK_COLOR_SLOTS)
    unassigned = sorted(s for s in regional_source_ids if s not in colors)
    fixed_hues = [_hex_to_hue(c) for c in NETWORK_COLOR_SLOTS.values()]
    palette = _generate_extended_palette(len(unassigned), fixed_hues)
    for source_id, color in zip(unassigned, palette, strict=True):
        colors[source_id] = color
    return colors

GLOBAL_COVERAGE_THRESHOLD = (359.0, 179.0)  # (min lon-span, min lat-span) to count as "global"

# Real-shape matching per source: a country (by Natural Earth ADM0_A3 -- NOT
# ISO_A3, which is "-99" for France and some other countries in this
# dataset, confirmed live) or a list of continents. Always clipped to the
# source's own declared coverage bbox(es) afterward -- see module
# docstring. Sources not listed here (or whose match produces an empty
# clip) fall back to the plain rectangle.
_SOURCE_REGION_MATCH: dict[str, dict] = {
    "nwis": {"iso_a3": ["USA"]},
    "bom": {"iso_a3": ["AUS"]},
    "hidroweb": {"iso_a3": ["BRA"]},
    "eccc": {"iso_a3": ["CAN"]},
    "hubeau": {"iso_a3": ["FRA"]},
    "nrfa": {"iso_a3": ["GBR"]},
    "snotel": {"iso_a3": ["USA"]},
    "cocorahs": {"iso_a3": ["USA"]},
    "wqp": {"iso_a3": ["USA"]},
    "ideam": {"iso_a3": ["COL"]},
    "opw": {"iso_a3": ["IRL"]},
    "dga": {"iso_a3": ["CHL"]},
    "ina": {"iso_a3": ["ARG"]},
    "lawa": {"iso_a3": ["NZL"]},
    "dinagua": {"iso_a3": ["URY"]},
    "dmh": {"iso_a3": ["PRY"]},
    "insivumeh": {"iso_a3": ["GTM"]},
    "dhm_np": {"iso_a3": ["NPL"]},
    "nea": {"iso_a3": ["SGP"]},
    "rwb": {"iso_a3": ["RWA"]},
    "nbi": {"iso_a3": ["BDI", "COD", "ETH", "KEN", "RWA", "SSD", "SDN", "TZA", "UGA"]},
    "conagua": {"iso_a3": ["MEX"]},
    "conagua_sih": {"iso_a3": ["MEX"]},
    # Ohio sub-national, same precedent as waterinfo/Flanders: USA's
    # whole-country shape clipped down to each entry's own Ohio-only
    # `coverage` bbox below.
    "ohio_epa_wq": {"iso_a3": ["USA"]},
    "ohio_epa_gw": {"iso_a3": ["USA"]},
    "ohio_dams": {"iso_a3": ["USA"]},
    "co_dwr_gw": {"iso_a3": ["USA"]},  # Colorado sub-national, same USA-clipped-to-bbox precedent
    "wise": {"continent": ["Europe"]},
    "sierem": {"continent": ["Africa", "Europe"]},
    "waterinfo": {"iso_a3": ["BEL"]},  # clipped to the Flanders-only bbox below
    "ameriflux": {"continent": ["North America", "South America"]},
}


def _is_global(coverage: tuple[BBox, ...]) -> bool:
    min_lon_span, min_lat_span = GLOBAL_COVERAGE_THRESHOLD
    return any(
        (b.max_lon - b.min_lon) >= min_lon_span and (b.max_lat - b.min_lat) >= min_lat_span
        for b in coverage
    )


def _is_implemented(adapter) -> bool:
    try:
        adapter.fetch_stations(bbox=_PROBE_BBOX, compartment=adapter.compartments[0])
    except AdapterNotImplementedError:
        return False
    except Exception:
        # A real network/API error still proves this isn't a stub -- stubs
        # raise AdapterNotImplementedError unconditionally, before any
        # request is made.
        return True
    return True


def _equal_earth_forward(lon: float, lat: float) -> tuple[float, float]:
    """Equal Earth projection (Savric, Jenny & Jenny, 2018), forward only --
    matches d3-geo-projection's `geoEqualEarth` / PROJ's `+proj=eqearth`.
    Returns raw projection units (not pixels); see the module-level
    `_EE_SCALE`/centering in `project_point` for the pixel mapping."""
    lam = math.radians(lon)
    phi = math.radians(lat)
    theta = math.asin(_EE_M * math.sin(phi))
    theta2 = theta * theta
    theta6 = theta2**3
    denom = _EE_M * (_EE_A1 + 3 * _EE_A2 * theta2 + theta6 * (7 * _EE_A3 + 9 * _EE_A4 * theta2))
    x = lam * math.cos(theta) / denom
    y = theta * (_EE_A1 + _EE_A2 * theta2 + theta6 * (_EE_A3 + _EE_A4 * theta2))
    return x, y


_EE_A1, _EE_A2, _EE_A3, _EE_A4 = 1.340264, -0.081106, 0.000893, 0.003796
_EE_M = math.sqrt(3) / 2.0
# The full sphere's raw projected extent: widest at the equator (lon=180),
# tallest at the poles (lat=90) -- used to scale/center the whole world
# into the SVG canvas below. Equal Earth's natural aspect ratio (~2.05:1)
# is slightly wider than the canvas's 2:1, so scaling to fit width (not
# height) is what avoids clipping; the small resulting vertical gap is
# centered automatically by anchoring both axes on SVG_WIDTH/2, SVG_HEIGHT/2
# rather than a separate offset.
_EE_X_MAX, _ = _equal_earth_forward(180.0, 0.0)
_, _EE_Y_MAX = _equal_earth_forward(0.0, 90.0)
_EE_SCALE = (SVG_WIDTH / 2.0) / _EE_X_MAX


def project_point(lon: float, lat: float) -> list[float]:
    """Equal Earth, scaled/centered to fill the SVG canvas -- see
    `_equal_earth_forward` for the projection itself."""
    x_raw, y_raw = _equal_earth_forward(lon, lat)
    x = SVG_WIDTH / 2.0 + x_raw * _EE_SCALE
    y = SVG_HEIGHT / 2.0 - y_raw * _EE_SCALE
    return [round(x, 1), round(y, 1)]


def geom_to_rings(geom, *, simplify_tolerance: float | None) -> list[list[list[float]]]:
    """Project a shapely geometry's exterior ring(s). `simplify_tolerance`
    is in input (lon/lat degree) units, applied before projection -- pass
    `None` to skip simplification entirely (not just `0`, which GEOS still
    treats as "drop exactly-collinear points": fatal for a geometry
    deliberately densified via `.segmentize()` so a straight lon/lat edge
    curves smoothly once projected, e.g. `real_coverage_shape`'s plain-
    rectangle fallback)."""
    if geom is None or geom.is_empty:
        return []
    if simplify_tolerance is not None:
        geom = geom.simplify(simplify_tolerance, preserve_topology=True)
    polys = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
    rings = []
    for p in polys:
        if p.exterior is None:
            continue
        rings.append([project_point(x, y) for x, y in p.exterior.coords])
    return rings


def fetch_countries() -> gpd.GeoDataFrame:
    response = httpx.get(_WORLD_OUTLINE_URL, timeout=30.0, follow_redirects=True)
    response.raise_for_status()
    gdf = gpd.GeoDataFrame.from_features(response.json()["features"], crs="EPSG:4326")
    return gdf[["ADM0_A3", "CONTINENT", "geometry"]]


def declared_boxes_union(coverage: tuple[BBox, ...]):
    """The plain shapely union of a source's own declared bbox(es) -- the
    shape used both as `real_coverage_shape`'s clip boundary and, when no
    region match exists at all, as the rendered shape itself."""
    return unary_union([shapely_box(b.min_lon, b.min_lat, b.max_lon, b.max_lat) for b in coverage])


def real_coverage_shape(source_id: str, coverage: tuple[BBox, ...], countries: gpd.GeoDataFrame):
    """A source's real country/continent shape, clipped to its own declared
    bbox(es) -- see module docstring for why the clip matters. Returns None
    if there's no region match or the clip is empty, so the caller can fall
    back to the plain rectangle."""
    match = _SOURCE_REGION_MATCH.get(source_id)
    if match is None:
        return None

    if "iso_a3" in match:
        selected = countries[countries["ADM0_A3"].isin(match["iso_a3"])]
    else:
        selected = countries[countries["CONTINENT"].isin(match["continent"])]
    if selected.empty:
        return None

    clipped = unary_union(selected.geometry.to_list()).intersection(declared_boxes_union(coverage))
    return clipped if not clipped.is_empty else None


def build_graticule() -> dict[str, list[list[list[float]]]]:
    """Every 30 degrees lon/lat, pre-projected so the client only ever
    draws already-projected points -- same reasoning as every other shape
    this module hands to the page. Parallels (constant latitude) are
    provably straight lines under Equal Earth -- y depends only on
    latitude, never longitude -- so two endpoints suffice; meridians
    curve, so each is sampled every 5 degrees of latitude."""
    meridians = [
        [project_point(lon, lat) for lat in range(-90, 91, 5)] for lon in range(-180, 181, 30)
    ]
    parallels = [
        [project_point(-180.0, lat), project_point(180.0, lat)] for lat in range(-90, 91, 30)
    ]
    return {"meridians": meridians, "parallels": parallels}


def build_map_data() -> dict:
    countries = fetch_countries()
    world = [
        {"rings": geom_to_rings(geom, simplify_tolerance=_WORLD_OUTLINE_SIMPLIFY_TOLERANCE)}
        for geom in countries.geometry
        if geom is not None and not geom.is_empty
    ]
    world = [c for c in world if c["rings"]]

    registry = _default_registry()
    regional_source_ids = [
        a.source for a in registry.values() if not _is_global(a.coverage)
    ]
    colors = _assign_colors(regional_source_ids)

    regional = []
    global_networks = []

    for adapter in registry.values():
        implemented = _is_implemented(adapter)
        entry_base = {
            "network": adapter.source,
            "compartments": list(adapter.compartments),
            "license": adapter.license,
            "implemented": implemented,
        }
        if _is_global(adapter.coverage):
            global_networks.append(entry_base)
            continue

        color = colors[adapter.source]
        shape = real_coverage_shape(adapter.source, adapter.coverage, countries)
        skip_label_if_small = shape is None
        if shape is not None:
            rings = geom_to_rings(shape, simplify_tolerance=_COVERAGE_SIMPLIFY_TOLERANCE)
        else:
            # No region match -- fall back to the plain declared bbox(es)
            # as the shape itself. Densified first (`.segmentize()`) so a
            # straight lon/lat edge still curves smoothly once projected
            # (Equal Earth's meridians aren't straight lines); simplify is
            # skipped entirely afterward, not just set to a 0 tolerance,
            # since GEOS' simplify still collapses those added points back
            # out even at tolerance 0 (they're exactly collinear pre-
            # projection -- that's the point of segmentizing them).
            shape = declared_boxes_union(adapter.coverage).segmentize(max_segment_length=3.0)
            rings = geom_to_rings(shape, simplify_tolerance=None)

        centroid = shape.centroid
        label_at = project_point(centroid.x, centroid.y)
        if skip_label_if_small:
            # Same guard the old plain-rectangle fallback had: a raw
            # declared bbox with no real-shape match can be too small on
            # screen for its network-name label to read cleanly -- a real
            # country/continent match is always worth labeling regardless
            # of size, so this only applies here.
            xs = [p[0] for ring in rings for p in ring]
            ys = [p[1] for ring in rings for p in ring]
            if not xs or (max(xs) - min(xs)) <= 40 or (max(ys) - min(ys)) <= 14:
                label_at = None
        regional.append({**entry_base, "color": color, "rings": rings, "label_at": label_at})

    return {
        "width": SVG_WIDTH,
        "height": SVG_HEIGHT,
        "world": world,
        "regional": regional,
        "global_networks": global_networks,
        "graticule": build_graticule(),
    }


HTML_TEMPLATE = """<title>hydrostations network coverage</title>
<style>
  .viz-root {{
    color-scheme: light;
    --surface-1:      #fcfcfb;
    --page:           #f9f9f7;
    --text-primary:   #0b0b0b;
    --text-secondary: #52514e;
    --muted:          #898781;
    --border:         rgba(11,11,11,0.10);
    --graticule:      #e1e0d9;
    --global-wash:    rgba(137,135,129,0.16);
    --land-fill:      #f2f1ec;
    --land-stroke:    #c3c2b7;
    --chip-bg:        #f2f1ec;
    --chip-active:    #0b0b0b;
    --chip-active-fg: #fcfcfb;
  }}
  @media (prefers-color-scheme: dark) {{
    :root:where(:not([data-theme="light"])) .viz-root {{
      color-scheme: dark;
      --surface-1:      #1a1a19;
      --page:           #0d0d0d;
      --text-primary:   #ffffff;
      --text-secondary: #c3c2b7;
      --muted:          #898781;
      --border:         rgba(255,255,255,0.10);
      --graticule:      #2c2c2a;
      --global-wash:    rgba(137,135,129,0.22);
      --land-fill:      #232322;
      --land-stroke:    #3a3a38;
      --chip-bg:        #232322;
      --chip-active:    #ffffff;
      --chip-active-fg: #0d0d0d;
    }}
  }}
  :root[data-theme="dark"] .viz-root {{
    color-scheme: dark;
    --surface-1:      #1a1a19;
    --page:           #0d0d0d;
    --text-primary:   #ffffff;
    --text-secondary: #c3c2b7;
    --muted:          #898781;
    --border:         rgba(255,255,255,0.10);
    --graticule:      #2c2c2a;
    --global-wash:    rgba(137,135,129,0.22);
    --land-fill:      #232322;
    --land-stroke:    #3a3a38;
    --chip-bg:        #232322;
    --chip-active:    #ffffff;
    --chip-active-fg: #0d0d0d;
  }}

  * {{ box-sizing: border-box; }}
  body {{ margin: 0; }}
  .viz-root {{
    font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
    background: var(--page);
    color: var(--text-primary);
    padding: 24px;
    min-height: 100vh;
  }}
  .viz-card {{
    max-width: 1100px;
    margin: 0 auto;
    background: var(--surface-1);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 20px 24px 24px;
  }}
  h1 {{ font-size: 18px; font-weight: 600; margin: 0 0 4px; }}
  .subtitle {{ font-size: 13px; color: var(--text-secondary); margin: 0 0 14px; max-width: 70ch; }}

  .compartment-filter {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 16px;
  }}
  .chip {{
    font: inherit;
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.02em;
    padding: 5px 11px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--chip-bg);
    color: var(--text-secondary);
    cursor: pointer;
  }}
  .chip.active {{ background: var(--chip-active); color: var(--chip-active-fg); border-color: var(--chip-active); }}

  .layout {{ display: flex; flex-direction: column; gap: 18px; }}
  .map-wrap {{
    position: relative;
    min-width: 0;
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
    background: var(--surface-1);
  }}
  svg {{ display: block; width: 100%; height: auto; }}
  .land-poly {{ fill: var(--land-fill); stroke: var(--land-stroke); stroke-width: 0.75; }}
  .graticule {{ stroke: var(--graticule); stroke-width: 1; }}
  .global-wash {{ fill: var(--global-wash); }}
  .coverage-shape {{ fill-opacity: 0.22; stroke-width: 1.2; cursor: pointer; }}
  .coverage-shape:hover {{ fill-opacity: 0.4; }}
  .coverage-shape.stub {{ stroke-dasharray: 5 3; fill-opacity: 0.08; }}
  .coverage-shape.stub:hover {{ fill-opacity: 0.16; }}
  .dimmed {{ display: none; }}
  .box-label {{
    font-size: 11px;
    font-weight: 600;
    fill: var(--text-primary);
    paint-order: stroke;
    stroke: var(--surface-1);
    stroke-width: 3px;
    pointer-events: none;
  }}

  .legend {{ font-size: 13px; border-top: 1px solid var(--border); padding-top: 16px; }}
  .legend h2 {{
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
    font-weight: 600;
    margin: 0 0 10px;
  }}
  .legend-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
    gap: 2px 12px;
  }}
  .legend-item {{
    display: flex;
    align-items: flex-start;
    gap: 8px;
    padding: 6px 4px;
    border-radius: 6px;
    cursor: pointer;
    user-select: none;
  }}
  .legend-item:hover {{ background: var(--border); }}
  .legend-item input {{ margin: 3px 0 0; accent-color: var(--text-primary); }}
  .swatch {{
    width: 14px;
    height: 14px;
    flex: 0 0 auto;
    border-radius: 3px;
    margin-top: 1px;
  }}
  .swatch.stub {{ opacity: 0.45; border: 1.5px dashed var(--muted); background: none !important; }}
  .legend-text {{ display: flex; flex-direction: column; }}
  .legend-label {{ color: var(--text-primary); font-weight: 600; }}
  .legend-meta {{ color: var(--muted); font-size: 11px; }}
  .legend-note {{
    margin-top: 14px;
    padding-top: 14px;
    border-top: 1px solid var(--border);
    color: var(--text-secondary);
    font-size: 12px;
    line-height: 1.5;
  }}

  #tooltip {{
    position: absolute;
    pointer-events: none;
    background: var(--text-primary);
    color: var(--surface-1);
    font-size: 12px;
    line-height: 1.4;
    padding: 6px 9px;
    border-radius: 6px;
    max-width: 260px;
    transform: translate(-50%, -100%);
    margin-top: -10px;
    opacity: 0;
    transition: opacity 0.08s;
    z-index: 10;
  }}
  #tooltip.visible {{ opacity: 1; }}
  #tooltip .tt-kind {{ color: var(--muted); font-weight: 600; text-transform: uppercase; font-size: 10px; letter-spacing: 0.03em; }}

  @media (max-width: 480px) {{
    .legend-grid {{ grid-template-columns: 1fr; }}
  }}
</style>

<div class="viz-root">
  <div class="viz-card">
    <div class="compartment-filter" id="compartment-filter"></div>
    <div class="layout">
      <div class="map-wrap">
        <svg id="map" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg"></svg>
      </div>
      <div class="legend">
        <h2>Networks</h2>
        <div class="legend-grid" id="legend"></div>
      </div>
    </div>
  </div>
</div>
<div id="tooltip"></div>

<script>
(function () {{
  const data = {data_json};
  const ALL_COMPARTMENTS = ["Q", "GW", "P", "SM", "ET", "SW", "SNOW", "WQ"];

  const svg = document.getElementById('map');
  const legend = document.getElementById('legend');
  const compartmentFilterEl = document.getElementById('compartment-filter');
  const tooltip = document.getElementById('tooltip');
  const wrap = document.querySelector('.map-wrap');
  const NS = 'http://www.w3.org/2000/svg';

  const activeCompartments = new Set(ALL_COMPARTMENTS);
  const activeNetworks = new Set(
    [...data.regional, ...data.global_networks].map(n => n.network)
  );

  function el(tag, attrs) {{
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    return e;
  }}

  function showTooltip(evt, kind, label) {{
    tooltip.innerHTML = '<div class="tt-kind">' + kind + '</div>' + label;
    tooltip.classList.add('visible');
    moveTooltip(evt);
  }}
  function moveTooltip(evt) {{
    const box = wrap.getBoundingClientRect();
    tooltip.style.left = (evt.clientX - box.left) + 'px';
    tooltip.style.top = (evt.clientY - box.top) + 'px';
  }}
  function hideTooltip() {{ tooltip.classList.remove('visible'); }}

  function ringsToPath(rings) {{
    return rings.map(ring => 'M' + ring.map(p => p.join(',')).join('L') + 'Z').join(' ');
  }}

  function lineToPath(points) {{
    return 'M' + points.map(p => p.join(',')).join('L');
  }}

  function matchesFilter(net) {{
    if (!activeNetworks.has(net.network)) return false;
    return net.compartments.some(c => activeCompartments.has(c));
  }}

  // world outline (context only, no interactivity of its own)
  for (const country of data.world) {{
    svg.appendChild(el('path', {{d: ringsToPath(country.rings), class: 'land-poly'}}));
  }}

  // graticule every 30 degrees lon, 30 degrees lat -- pre-projected in
  // Python (meridians curve under Equal Earth, so a plain SVG line won't
  // do; parallels are provably still straight, but drawn the same way
  // for one consistent code path).
  for (const meridian of data.graticule.meridians) {{
    svg.appendChild(el('path', {{d: lineToPath(meridian), class: 'graticule', fill: 'none'}}));
  }}
  for (const parallel of data.graticule.parallels) {{
    svg.appendChild(el('path', {{d: lineToPath(parallel), class: 'graticule', fill: 'none'}}));
  }}

  const shapeEls = [];

  // global-coverage networks: a single background wash, not a competing hue
  for (const net of data.global_networks) {{
    const rect = el('rect', {{
      x: 0, y: 0, width: data.width, height: data.height,
      class: 'global-wash' + (net.implemented ? '' : ' stub'),
    }});
    rect.addEventListener('mousemove', e => showTooltip(e, net.network,
      'Global coverage &middot; ' + net.compartments.join(', ') +
      (net.implemented ? '' : ' &middot; not yet implemented')));
    rect.addEventListener('mouseleave', hideTooltip);
    svg.appendChild(rect);
    shapeEls.push({{ el: rect, net }});
  }}

  for (const net of data.regional) {{
    const shapeEl = el('path', {{
      d: ringsToPath(net.rings), fill: net.color, stroke: net.color,
      class: 'coverage-shape' + (net.implemented ? '' : ' stub'),
    }});
    shapeEl.addEventListener('mousemove', e => showTooltip(e, net.network,
      net.compartments.join(', ') + (net.implemented ? '' : ' &middot; not yet implemented')));
    shapeEl.addEventListener('mouseleave', hideTooltip);
    svg.appendChild(shapeEl);
    shapeEls.push({{ el: shapeEl, net }});

    if (net.label_at) {{
      const [x, y] = net.label_at;
      const label = el('text', {{
        x, y, 'text-anchor': 'middle', 'dominant-baseline': 'middle', class: 'box-label',
      }});
      label.textContent = net.network;
      label.style.pointerEvents = 'none';
      svg.appendChild(label);
      shapeEls.push({{ el: label, net, isLabel: true }});
    }}
  }}

  function applyFilters() {{
    for (const {{ el, net }} of shapeEls) {{
      el.classList.toggle('dimmed', !matchesFilter(net));
    }}
  }}

  // compartment filter chips
  for (const c of ALL_COMPARTMENTS) {{
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'chip active';
    chip.textContent = c;
    chip.addEventListener('click', () => {{
      if (activeCompartments.has(c)) {{
        activeCompartments.delete(c);
        chip.classList.remove('active');
      }} else {{
        activeCompartments.add(c);
        chip.classList.add('active');
      }}
      applyFilters();
    }});
    compartmentFilterEl.appendChild(chip);
  }}

  function legendRow(net, colorSwatchHtml, label, meta) {{
    const row = document.createElement('label');
    row.className = 'legend-item';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.checked = true;
    input.addEventListener('change', () => {{
      if (input.checked) activeNetworks.add(net.network);
      else activeNetworks.delete(net.network);
      applyFilters();
    }});
    row.appendChild(input);
    const rest = document.createElement('span');
    rest.style.display = 'contents';
    rest.innerHTML = colorSwatchHtml +
      '<div class="legend-text"><span class="legend-label">' + label +
      '</span><span class="legend-meta">' + meta + '</span></div>';
    row.appendChild(rest);
    return row;
  }}

  for (const net of data.regional) {{
    const swatchClass = 'swatch' + (net.implemented ? '' : ' stub');
    const swatchStyle = net.implemented ? ('background:' + net.color + ';') : '';
    const swatch = '<span class="' + swatchClass + '" style="' + swatchStyle + '"></span>';
    legend.appendChild(legendRow(net, swatch, net.network, net.compartments.join(', ')));
  }}
  for (const net of data.global_networks) {{
    const swatchClass = 'swatch' + (net.implemented ? '' : ' stub');
    const swatch = '<span class="' + swatchClass + '" style="background: var(--global-wash);"></span>';
    legend.appendChild(legendRow(net, swatch, net.network + ' (global)', net.compartments.join(', ')));
  }}

  // Tell an embedding parent page our real content height, so a fixed-
  // height iframe (the landing page's) can size itself to fit without an
  // inner scrollbar -- this legend keeps growing as networks are added,
  // so a hardcoded iframe height would need re-tuning by hand forever
  // otherwise. Harmless (and ignored) when not embedded.
  function reportHeight() {{
    parent.postMessage(
      {{type: 'hydrostations-viz-height', height: document.documentElement.scrollHeight}},
      '*'
    );
  }}
  window.addEventListener('resize', reportHeight);
  window.addEventListener('load', reportHeight);
  reportHeight();
  setTimeout(reportHeight, 300); // after web-font swap reflow, if any
}})();
</script>
"""


def render_html(map_data: dict) -> str:
    return HTML_TEMPLATE.format(
        width=map_data["width"],
        height=map_data["height"],
        data_json=json.dumps(map_data),
    )


def main() -> None:
    map_data = build_map_data()
    html = render_html(map_data)
    out_path = Path(__file__).parent / "coverage_map.html"
    out_path.write_text(html)
    print(f"wrote {out_path} ({len(html) / 1024:.0f} KB)")
    for net in map_data["regional"] + map_data["global_networks"]:
        status = "implemented" if net["implemented"] else "stub"
        shape_kind = "real shape" if net.get("rings") else "bbox"
        print(f"  {net['network']}: {net['compartments']} ({status}, {shape_kind})")


if __name__ == "__main__":
    main()
