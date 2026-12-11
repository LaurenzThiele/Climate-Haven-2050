"""Exact area-weighted aggregation from regular lat/lon rasters to H3 cells.

For a raster with ``ny × nx`` cells and ``n`` hexagons we build a sparse matrix ``W`` (n × ny·nx)
whose entries are the *area* of each raster cell covered by each hexagon: the exact coverage
fraction (from ``exactextract``) times the spherical area of the raster cell, which scales with
cos(latitude). Aggregating any field is then a sparse matrix product, and missing values are
handled by renormalising with the weights of valid cells only:

    mean_h = Σ_p W[h,p] · x_p · valid_p  /  Σ_p W[h,p] · valid_p

Coarse climate grids (0.25°) are therefore never "resampled"; each hexagon receives the
area-weighted mean of the source cells it overlaps, which is the right operation for intensive
quantities such as day counts or temperatures. Extensive quantities (population) use
:func:`aggregate_sum` instead.
"""

from __future__ import annotations

from dataclasses import dataclass

import geopandas as gpd
import numpy as np
import scipy.sparse as sp
from exactextract import exact_extract
from exactextract.raster import NumPyRasterSource
from numpy.typing import NDArray

EARTH_RADIUS_KM = 6371.0088


@dataclass(frozen=True)
class RegularGrid:
    """A north-up regular lat/lon grid covering ``[west, east] × [south, north]``."""

    west: float
    south: float
    east: float
    north: float
    nx: int
    ny: int

    @property
    def dx(self) -> float:
        """Cell width (degrees)."""
        return (self.east - self.west) / self.nx

    @property
    def dy(self) -> float:
        """Cell height (degrees)."""
        return (self.north - self.south) / self.ny

    def row_lats(self) -> NDArray[np.float64]:
        """Latitude of each row centre, north to south."""
        return np.asarray(self.north - (np.arange(self.ny) + 0.5) * self.dy, dtype=np.float64)

    def col_lons(self) -> NDArray[np.float64]:
        """Longitude of each column centre, west to east."""
        return np.asarray(self.west + (np.arange(self.nx) + 0.5) * self.dx, dtype=np.float64)

    def cell_area_km2(self) -> NDArray[np.float64]:
        """Spherical area of the cells in each row (km²), north to south."""
        lat_n = np.radians(self.north - np.arange(self.ny) * self.dy)
        lat_s = np.radians(self.north - (np.arange(self.ny) + 1) * self.dy)
        return EARTH_RADIUS_KM**2 * np.radians(self.dx) * (np.sin(lat_n) - np.sin(lat_s))


def build_weights(grid: RegularGrid, cells: gpd.GeoDataFrame) -> sp.csr_matrix:
    """Sparse (n_cells × ny·nx) matrix of overlap areas in km² between hexagons and raster cells."""
    dummy = np.zeros((grid.ny, grid.nx), dtype=np.float32)
    src = NumPyRasterSource(dummy, xmin=grid.west, ymin=grid.south, xmax=grid.east, ymax=grid.north)
    df = exact_extract(src, cells[["geometry"]], ["cell_id", "coverage"], output="pandas")
    rows: list[NDArray[np.int64]] = []
    cols: list[NDArray[np.int64]] = []
    vals: list[NDArray[np.float64]] = []
    row_area = grid.cell_area_km2()
    for i, (ids, cov) in enumerate(zip(df["cell_id"], df["coverage"], strict=True)):
        ids = np.asarray(ids, dtype=np.int64)
        if ids.size == 0:
            continue
        rows.append(np.full(ids.size, i, dtype=np.int64))
        cols.append(ids)
        vals.append(np.asarray(cov, dtype=np.float64) * row_area[ids // grid.nx])
    n_pix = grid.nx * grid.ny
    if not rows:
        return sp.csr_matrix((len(cells), n_pix))
    w = sp.coo_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
        shape=(len(cells), n_pix),
    )
    return w.tocsr()


def aggregate_mean(
    weights: sp.csr_matrix, values: NDArray[np.floating], min_valid_frac: float = 0.0
) -> NDArray[np.float64]:
    """Area-weighted mean of a raster field per hexagon, ignoring NaNs.

    Args:
        weights: Output of :func:`build_weights`.
        values: Raster values, shape ``(ny, nx)`` or flat ``(ny*nx,)``.
        min_valid_frac: Minimum share of the hexagon's overlap area that must be covered by valid
            (non-NaN) cells; otherwise NaN is returned.
    """
    flat = np.asarray(values, dtype=np.float64).ravel()
    valid = np.isfinite(flat)
    num = weights @ np.where(valid, flat, 0.0)
    den = weights @ valid.astype(np.float64)
    total = np.asarray(weights.sum(axis=1)).ravel()
    with np.errstate(invalid="ignore", divide="ignore"):
        out = num / den
        out[(den <= 0) | (den < min_valid_frac * total)] = np.nan
    return np.asarray(out)


def valid_fraction(weights: sp.csr_matrix, values: NDArray[np.floating]) -> NDArray[np.float64]:
    """Share of each hexagon's overlap area covered by valid (finite) raster cells."""
    valid = np.isfinite(np.asarray(values, dtype=np.float64).ravel()).astype(np.float64)
    total = np.asarray(weights.sum(axis=1)).ravel()
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.asarray((weights @ valid) / total)


def aggregate_sum(
    weights: sp.csr_matrix, values: NDArray[np.floating], grid: RegularGrid
) -> NDArray[np.float64]:
    """Sum an *extensive* raster (e.g. people per cell) over hexagons by covered fraction."""
    flat = np.nan_to_num(np.asarray(values, dtype=np.float64).ravel(), nan=0.0)
    area = np.repeat(grid.cell_area_km2(), grid.nx)
    frac = weights.multiply(1.0 / area[None, :])
    return np.asarray(sp.csr_matrix(frac) @ flat)
