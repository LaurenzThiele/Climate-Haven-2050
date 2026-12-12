"""H3 cells as GIS geometries.

H3 cell boundaries are geodesic polygons given as (lat, lng) vertices. To use them with planar GIS
tooling in EPSG:4326 we must handle two special cases:

* **Antimeridian:** cells straddling ±180° have vertices on both sides. Naively joining them makes a
  polygon spanning the whole globe. We unwrap longitudes to [0, 360), clip at 180° and shift the
  eastern part back by −360°, returning a two-part MultiPolygon.
* **Poles:** the two cells containing a pole are approximated by a latitude cap (they are ocean or
  Antarctic ice and never habitable, so the approximation is immaterial).
"""

from __future__ import annotations

from collections.abc import Iterable

import geopandas as gpd
import h3
import numpy as np
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.geometry.base import BaseGeometry


def all_cells(resolution: int) -> list[str]:
    """Every H3 cell at ``resolution`` (288,122 cells at resolution 4)."""
    cells: list[str] = []
    for base in h3.get_res0_cells():
        cells.extend(h3.cell_to_children(base, resolution))
    return sorted(cells)


def crosses_antimeridian(lngs: Iterable[float]) -> bool:
    """True if a vertex ring jumps across ±180° (consecutive span > 180°)."""
    arr = np.asarray(list(lngs))
    return bool(arr.max() - arr.min() > 180.0)


def cell_polygon(cell: str) -> BaseGeometry:
    """Shapely geometry (lon/lat, EPSG:4326) of an H3 cell, split at the antimeridian."""
    boundary = h3.cell_to_boundary(cell)
    lats = [p[0] for p in boundary]
    lngs = [p[1] for p in boundary]
    res = h3.get_resolution(cell)
    if cell in (h3.latlng_to_cell(90.0, 0.0, res), h3.latlng_to_cell(-90.0, 0.0, res)):
        north = np.mean(lats) > 0
        edge = min(lats) if north else max(lats)
        return box(-180.0, edge, 180.0, 90.0) if north else box(-180.0, -90.0, 180.0, edge)
    if not crosses_antimeridian(lngs):
        return Polygon(zip(lngs, lats, strict=True))
    unwrapped = Polygon(zip([x + 360.0 if x < 0 else x for x in lngs], lats, strict=True))
    west = unwrapped.intersection(box(0.0, -90.0, 180.0, 90.0))
    east = affinity.translate(unwrapped.intersection(box(180.0, -90.0, 540.0, 90.0)), xoff=-360.0)
    parts = [g for g in (west, east) if not g.is_empty and g.area > 0]
    polys: list[Polygon] = []
    for g in parts:
        polys.extend(g.geoms if isinstance(g, MultiPolygon) else [g])
    return MultiPolygon(polys)


def cells_to_geodataframe(cells: list[str]) -> gpd.GeoDataFrame:
    """GeoDataFrame of cells with centroid lat/lon and geodesic area (km²)."""
    centers = [h3.cell_to_latlng(c) for c in cells]
    return gpd.GeoDataFrame(
        {
            "h3": cells,
            "lat": np.array([c[0] for c in centers]),
            "lon": np.array([c[1] for c in centers]),
            "area_km2": np.array([h3.cell_area(c, unit="km^2") for c in cells]),
        },
        geometry=[cell_polygon(c) for c in cells],
        crs="EPSG:4326",
    )
