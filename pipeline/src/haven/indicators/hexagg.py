"""Shared helpers to aggregate raster and polygon sources onto the land H3 grid.

Weight matrices are cached per source grid in ``data/interim/weights`` because building them is
the expensive step; aggregating each additional field is then a single sparse product.
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from rasterio.features import rasterize
from rasterio.transform import from_origin

from haven.grid.build import load_grid
from haven.grid.weights import RegularGrid, build_weights
from haven.paths import INTERIM_DIR

log = logging.getLogger(__name__)

WEIGHTS_DIR: Path = INTERIM_DIR / "weights"


def cached_weights(
    name: str, grid: RegularGrid, cells: gpd.GeoDataFrame | None = None
) -> sp.csr_matrix:
    """Weights (land cells × raster cells) for ``grid``, built once and cached under ``name``."""
    path = WEIGHTS_DIR / f"{name}.npz"
    if cells is None:
        cells = load_grid(habitable_only=False)
    if path.exists():
        w = sp.load_npz(path).tocsr()
        if w.shape == (len(cells), grid.nx * grid.ny):
            return w
        log.info("cached weights %s have stale shape %s; rebuilding", name, w.shape)
    log.info("building weights %s (%d cells × %d×%d raster)", name, len(cells), grid.ny, grid.nx)
    w = build_weights(grid, cells)
    path.parent.mkdir(parents=True, exist_ok=True)
    sp.save_npz(path, w)
    return w


def rasterize_ids(gdf: gpd.GeoDataFrame, grid: RegularGrid) -> NDArray[np.int32]:
    """Rasterise polygons as their positional index (0..n-1); -1 where no polygon."""
    transform = from_origin(grid.west, grid.north, grid.dx, grid.dy)
    shapes = (
        (geom, i) for i, geom in enumerate(gdf.geometry) if geom is not None and not geom.is_empty
    )
    return rasterize(
        shapes, out_shape=(grid.ny, grid.nx), transform=transform, fill=-1, dtype="int32"
    )


def ids_to_values(ids: NDArray[np.int32], values: NDArray[np.floating]) -> NDArray[np.float64]:
    """Map a raster of polygon indices to polygon attribute values (NaN where no polygon)."""
    lut = np.append(np.asarray(values, dtype=np.float64), np.nan)  # index -1 -> NaN
    return lut[np.where(ids < 0, len(values), ids)]
