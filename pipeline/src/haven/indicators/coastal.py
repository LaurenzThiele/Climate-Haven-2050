"""Coastal flood exposure: share of a cell's land at or below an extreme coastal water level.

Method (a transparent "bathtub" model at ~90 m):

1. **Ocean mask.** Natural Earth non-land, excluding the Caspian Sea (an endorheic lake 28 m below
   sea level that Natural Earth leaves out of both its land and lake layers).
2. **Coastal zone.** Cells that touch the ocean plus two H3 rings inland (~80 km), so low-lying
   deltas extending inland (Bengal, Mekong, Nile) are included while far-inland depressions are
   not. Pixels below −10 m are also ignored: no coastal polder is that deep (the lowest, in the
   Netherlands, reach about −7 m), whereas inland depressions near coasts (Dead Sea) are.
3. **Elevation histograms.** Every Copernicus GLO-90 tile overlapping the coastal zone is read at
   full resolution together with its water-body mask (WBM); land pixels (WBM = 0) are binned by
   elevation per H3 cell, weighted by pixel area. Any water level can then be evaluated without
   re-reading the DEM.
4. **Exposure.** ``share(h) = land area with elevation ≤ h / cell land area``, where
   ``h = extreme water allowance + sea-level rise``. The allowance (2 m) stands in for the present
   1-in-100-year extreme still-water level, which is of order 1–3 m on most coasts (Muis et al.
   2016); no open, reachable global dataset of extreme sea levels was available (see DECISIONS).
   Sea-level rise uses IPCC AR6 global-mean projections for 2050 relative to 1995–2014.

Limitations (documented): DSM elevations include buildings and canopy (underestimates exposure in
cities and forests), no flood defences (overestimates exposure behind dikes, e.g. the Netherlands),
no vertical land motion or regional sea-level pattern, and no hydrological connectivity beyond the
coastal-zone rule.
"""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import rasterio
from numpy.typing import NDArray
from rasterio.features import rasterize
from scipy import ndimage

from haven.grid.build import load_grid, rasterize_layer, zonal_mean
from haven.indicators.dem import (
    GDAL_ENV,
    PX_PER_DEG,
    tile_list,
    tile_origin,
    tile_url,
)
from haven.paths import INTERIM_DIR
from haven.sources.registry import natural_earth

log = logging.getLogger(__name__)

HIST_PATH: Path = INTERIM_DIR / "coastal" / "elevation_histograms.parquet"
OCEAN_STEP = 1.0 / 60.0
CASPIAN_POINT = (50.5, 42.0)  # lon, lat inside the Caspian Sea
MIN_ELEV = -10.0
# Elevation bin edges (m): fine resolution near sea level where thresholds are evaluated.
BIN_EDGES: NDArray[np.float64] = np.concatenate(
    [[MIN_ELEV, -5.0, -2.0, -1.0], np.arange(0.0, 6.0001, 0.1), [7.0, 8.0, 10.0, 15.0, 20.0]]
)
COASTAL_RINGS = 2
SKIP_ABOVE_M = 30.0

# IPCC AR6 WG1 Table 9.9: GMSL rise (m) in 2050 relative to 1995–2014, median and likely range.
AR6_GMSL_2050: dict[str, dict[str, float]] = {
    "ssp245": {"p50": 0.20, "p17": 0.17, "p83": 0.26},
    "ssp585": {"p50": 0.23, "p17": 0.20, "p83": 0.29},
}
EXTREME_ALLOWANCE_M = 2.0


def ocean_raster() -> NDArray[np.uint8]:
    """1′ global raster: 1 = ocean (non-land excluding the Caspian), 0 otherwise."""
    land = rasterize_layer(gpd.read_file(natural_earth("land")), OCEAN_STEP)
    water = land == 0
    labels, _ = ndimage.label(water)
    lon, lat = CASPIAN_POINT
    row = int((90.0 - lat) / OCEAN_STEP)
    col = int((lon + 180.0) / OCEAN_STEP)
    caspian = labels[row, col]
    if caspian == 0:
        raise RuntimeError("Caspian reference point is not water in the land raster")
    water[labels == caspian] = False
    return water.astype(np.uint8)


def coastal_zone(cells: gpd.GeoDataFrame, ocean_frac: NDArray[np.float64]) -> NDArray[np.bool_]:
    """Land cells touching the ocean, expanded by ``COASTAL_RINGS`` H3 rings."""
    touching = set(cells.loc[ocean_frac > 0, "h3"])
    zone: set[str] = set()
    for c in touching:
        zone.update(h3.grid_disk(c, COASTAL_RINGS))
    return cells["h3"].isin(zone).to_numpy()


def _tile_min(coarse: NDArray[np.float32], name: str) -> float:
    lat, lon = tile_origin(name)
    r0, c0 = (90 - (lat + 1)) * PX_PER_DEG, (lon + 180) * PX_PER_DEG
    block = coarse[r0 : r0 + PX_PER_DEG, c0 : c0 + PX_PER_DEG]
    return float(np.nanmin(block)) if np.isfinite(block).any() else -np.inf


def _tile_box(name: str) -> tuple[float, float, float, float]:
    lat, lon = tile_origin(name)
    return lon, lat, lon + 1.0, lat + 1.0


def _tile_histograms(
    name: str, zone_cells: gpd.GeoDataFrame
) -> list[tuple[str, NDArray[np.float64]]]:
    """Per-cell elevation histograms (km² per bin) of land pixels in one DEM tile."""
    west, south, east, north = _tile_box(name)
    sub = zone_cells.cx[west:east, south:north]
    if sub.empty:
        return []
    base = tile_url(name).rsplit("/", 1)[0]
    with rasterio.Env(**GDAL_ENV):
        with rasterio.open(f"/vsicurl/{tile_url(name)}") as ds:
            dem = ds.read(1)
            transform = ds.transform
        wbm_name = name.removesuffix("_DEM") + "_WBM.tif"
        wbm_url = f"/vsicurl/{base}/AUXFILES/{wbm_name}"
        with rasterio.open(wbm_url) as ds:
            wbm = ds.read(1)
    if wbm.shape != dem.shape:
        raise RuntimeError(f"WBM/DEM shape mismatch in {name}")
    owner = rasterize(
        ((g, i) for i, g in enumerate(sub.geometry)),
        out_shape=dem.shape,
        transform=transform,
        fill=-1,
        dtype="int32",
    )
    rows = np.arange(dem.shape[0])
    lat_rows = transform.f + (rows + 0.5) * transform.e
    px_area = (
        (6371.0088 * np.radians(abs(transform.e)))
        * (6371.0088 * np.radians(transform.a))
        * np.cos(np.radians(lat_rows))
    )
    area = np.broadcast_to(px_area[:, None], dem.shape)
    keep = (owner >= 0) & (wbm == 0) & (dem >= MIN_ELEV)
    out: list[tuple[str, NDArray[np.float64]]] = []
    idx = owner[keep]
    elev = dem[keep]
    a = area[keep]
    bins = np.clip(np.searchsorted(BIN_EDGES, elev, side="right") - 1, 0, len(BIN_EDGES) - 1)
    # Last bin collects everything above the top edge.
    for i in np.unique(idx):
        sel = idx == i
        hist = np.bincount(bins[sel], weights=a[sel], minlength=len(BIN_EDGES))
        out.append((sub["h3"].iloc[i], hist))
    return out


def build_histograms(workers: int = 24) -> Path:
    """Read every coastal-zone DEM tile and store per-cell elevation histograms."""
    if HIST_PATH.exists():
        return HIST_PATH
    os.environ.update(GDAL_ENV)
    cells = load_grid(habitable_only=False)
    ocean = ocean_raster()
    ocean_frac = zonal_mean(ocean, cells)
    zone = coastal_zone(cells, ocean_frac)
    zone_cells = cells.loc[zone, ["h3", "geometry"]].reset_index(drop=True)
    tiles = [
        t
        for t in tile_list()
        if not zone_cells.cx[
            _tile_box(t)[0] : _tile_box(t)[2], _tile_box(t)[1] : _tile_box(t)[3]
        ].empty
    ]
    log.info(
        "coastal zone: %d cells (%d touch ocean); %d DEM tiles to read",
        int(zone.sum()),
        int((ocean_frac > 0).sum()),
        len(tiles),
    )
    acc: dict[str, NDArray[np.float64]] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for k, result in enumerate(pool.map(lambda t: _tile_histograms(t, zone_cells), tiles), 1):
            for cell, hist in result:
                acc[cell] = acc.get(cell, 0.0) + hist
            if k % 500 == 0:
                log.info("coastal DEM tiles: %d/%d", k, len(tiles))
    df = pd.DataFrame.from_dict(
        acc, orient="index", columns=[f"b{i:03d}" for i in range(len(BIN_EDGES))]
    )
    df.index.name = "h3"
    df = df.reset_index()
    ocean_df = pd.DataFrame({"h3": cells["h3"], "ocean_frac": ocean_frac, "coastal_zone": zone})
    df = ocean_df.merge(df, on="h3", how="left")
    HIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(HIST_PATH, index=False)
    return HIST_PATH


def share_below(
    hist: NDArray[np.float64], land_area: NDArray[np.float64], level: float
) -> NDArray[np.float64]:
    """Share of land area at or below ``level`` metres, interpolating linearly within a bin."""
    edges = np.append(BIN_EDGES, BIN_EDGES[-1] + 1e9)
    lower, upper = edges[:-1], edges[1:]
    frac_in_bin = np.clip((level - lower) / (upper - lower), 0.0, 1.0)
    below = np.nansum(hist * frac_in_bin[None, :], axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        share = np.where(land_area > 0, below / land_area, np.nan)
    return np.clip(share, 0.0, 1.0)


def coastal_exposure_h3() -> pd.DataFrame:
    """Coastal exposure share for baseline and 2050 (p17/p50/p83 sea-level rise per scenario)."""
    df = pd.read_parquet(build_histograms())
    cells = load_grid(habitable_only=False)[["h3", "land_frac", "area_km2"]]
    df = cells.merge(df, on="h3", how="left")
    bins = [c for c in df.columns if c.startswith("b") and c[1:].isdigit()]
    hist = df[bins].to_numpy(dtype=np.float64)
    land_area = df["land_frac"].to_numpy() * df["area_km2"].to_numpy()
    # Cells outside the coastal zone have no exposure (0); inside, missing histogram = no DEM data.
    inside = df["coastal_zone"].fillna(False).to_numpy(dtype=bool)
    out = pd.DataFrame({"h3": df["h3"]})

    def _share(level: float) -> NDArray[np.float64]:
        s = share_below(np.nan_to_num(hist), land_area, level)
        s[~inside] = 0.0
        s[inside & ~np.isfinite(hist).any(axis=1)] = np.nan
        return s

    out["baseline"] = _share(EXTREME_ALLOWANCE_M)
    for scen, q in AR6_GMSL_2050.items():
        for stat, slr in q.items():
            out[f"{scen}_{stat}"] = _share(EXTREME_ALLOWANCE_M + slr)
    out["ocean_frac"] = df["ocean_frac"].to_numpy()
    return out
