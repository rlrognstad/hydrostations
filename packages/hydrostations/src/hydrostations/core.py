from __future__ import annotations

import warnings
from collections.abc import Sequence

import geopandas as gpd
import pandas as pd

from hydrostations.adapters.base import BBox, SourceAdapter
from hydrostations.basins import resolve_basin_bbox
from hydrostations.exceptions import AdapterNotImplementedError
from hydrostations.register import build_adapters
from hydrostations.schema import COMPARTMENTS, empty_stations_frame, validate_stations_frame


def _default_registry() -> dict[str, SourceAdapter]:
    return build_adapters()


def _coerce_bbox(bbox: BBox | tuple[float, float, float, float] | Sequence[float]) -> BBox:
    if isinstance(bbox, BBox):
        return bbox
    try:
        min_lon, min_lat, max_lon, max_lat = bbox
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "bbox must be a BBox or a (min_lon, min_lat, max_lon, max_lat) sequence, "
            f"got {bbox!r}"
        ) from exc
    return BBox(
        min_lon=float(min_lon),
        min_lat=float(min_lat),
        max_lon=float(max_lon),
        max_lat=float(max_lat),
    )


def get_stations(
    *,
    basin: str | None = None,
    bbox: BBox | tuple[float, float, float, float] | None = None,
    compartment: str | None = None,
    source: str | Sequence[str] | None = None,
) -> gpd.GeoDataFrame:
    """Fetch stations across one or more sources as a normalized GeoDataFrame.

    `basin` is resolved to a bounding box for spatial filtering -- a
    temporary approach pending the HydroBASINS crosswalk (see
    `hydrostations.basins`). `bbox` is the same kind of filter given
    directly, as a `(min_lon, min_lat, max_lon, max_lat)` sequence (WGS84
    degrees -- the same order every register entry's `coverage` boxes use)
    or a `hydrostations.adapters.base.BBox`. Passing both `basin` and `bbox`
    is rejected rather than guessing which one wins. Sources with a
    not-yet-implemented adapter are silently skipped when `source` is unset
    (a broad query), but raise if explicitly requested by name.
    """
    if compartment is not None and compartment not in COMPARTMENTS:
        raise ValueError(f"compartment must be one of {COMPARTMENTS}, got {compartment!r}")
    if basin is not None and bbox is not None:
        raise ValueError("pass either basin= or bbox=, not both")

    if basin is not None:
        resolved_bbox = resolve_basin_bbox(basin)
    elif bbox is not None:
        resolved_bbox = _coerce_bbox(bbox)
    else:
        resolved_bbox = None
    registry = _default_registry()

    if source is None:
        selected = list(registry.values())
        explicit = False
    else:
        names = [source] if isinstance(source, str) else list(source)
        selected = []
        for name in names:
            try:
                selected.append(registry[name.lower()])
            except KeyError as exc:
                raise ValueError(
                    f"unknown source {name!r}; known sources: {sorted(registry)}"
                ) from exc
        explicit = True

    frames = []
    for adapter in selected:
        if compartment is not None and compartment not in adapter.compartments:
            continue
        try:
            frame = adapter.fetch_stations(bbox=resolved_bbox, compartment=compartment)
        except AdapterNotImplementedError as exc:
            if explicit:
                raise
            warnings.warn(str(exc), stacklevel=2)
            continue
        if frame.empty:
            continue
        validate_stations_frame(frame)
        frames.append(frame)

    if not frames:
        return empty_stations_frame()

    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs="EPSG:4326")
