"""Present-day population per H3 cell: HRSL where available, dasymetric fallback elsewhere.

**HRSL** (Meta/CIESIN, ~2020) is a 1″ (~30 m) global mosaic of 237 COGs. Each COG is read at its
32× overview (~1 km); overview pixel sums preserve the full-resolution totals (verified), so
summing overview pixels by H3 cell gives cell totals. Pixels go to the cell containing their centre.

**Gaps.** HRSL has (almost) no coverage of several large countries (China, Russia, Canada,
Australia, Iran, Myanmar, Sudan, Ukraine, ...). For every country where HRSL captures < 50 % of the
Natural Earth population estimate (``POP_EST``, ~2019), the national total is instead allocated to
its cells in proportion to built-up area from ESA WorldCover 2021 (read at its 32× overview,
~320 m), a standard dasymetric approach. The ``pop_source`` column records which method was used.
"""

from __future__ import annotations

import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from numpy.typing import NDArray
from rasterio.features import rasterize

from haven.grid.build import load_grid
from haven.indicators.dem import GDAL_ENV
from haven.paths import INTERIM_DIR, RAW_DIR
from haven.sources.http import fetch
from haven.sources.registry import load_sources

log = logging.getLogger(__name__)

POP_PATH: Path = INTERIM_DIR / "population" / "population_h3.parquet"
HRSL_PATH: Path = INTERIM_DIR / "population" / "hrsl_h3.parquet"
BUILT_PATH: Path = INTERIM_DIR / "population" / "worldcover_built_h3.parquet"
OVERVIEW_FACTOR = 32
COVERAGE_MIN = 0.5
WORLDCOVER_BUILT = 50


def cog_urls() -> list[str]:
    """URLs of all COGs referenced by the HRSL VRT."""
    src = load_sources()["hrsl_population"]
    vrt = fetch(src.files["vrt"], RAW_DIR / "hrsl" / "hrsl_general-latest.vrt")
    names = re.findall(
        r"<SourceFilename relativeToVRT=\"1\">([^<]+)</SourceFilename>", vrt.read_text()
    )
    return [f"{src.base_url}/{n}" for n in names]


def _cog_sums(url: str, cells: gpd.GeoDataFrame) -> tuple[NDArray[np.int64], NDArray[np.float64]]:
    with rasterio.Env(**GDAL_ENV), rasterio.open(f"/vsicurl/{url}") as ds:
        if OVERVIEW_FACTOR not in ds.overviews(1):
            raise RuntimeError(f"{url} lacks a {OVERVIEW_FACTOR}x overview")
        shape = (ds.height // OVERVIEW_FACTOR, ds.width // OVERVIEW_FACTOR)
        arr = ds.read(1, out_shape=shape)
        transform = ds.transform * ds.transform.scale(ds.width / shape[1], ds.height / shape[0])
        b = ds.bounds
    sub = cells.cx[b.left : b.right, b.bottom : b.top]
    if sub.empty:
        return np.array([], dtype=np.int64), np.array([])
    owner = rasterize(
        ((g, i) for i, g in enumerate(sub.geometry)),
        out_shape=shape,
        transform=transform,
        fill=-1,
        dtype="int32",
    )
    keep = (owner >= 0) & np.isfinite(arr) & (arr > 0)
    sums = np.bincount(owner[keep], weights=arr[keep], minlength=len(sub))
    nz = np.nonzero(sums)[0]
    return sub.index.to_numpy()[nz], sums[nz]


def hrsl_h3(workers: int = 16) -> pd.DataFrame:
    """HRSL population sums per land H3 cell (cached)."""
    if HRSL_PATH.exists():
        return pd.read_parquet(HRSL_PATH)
    os.environ.update(GDAL_ENV)
    cells = load_grid(habitable_only=False)
    total = np.zeros(len(cells))
    urls = cog_urls()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for k, (idx, sums) in enumerate(pool.map(lambda u: _cog_sums(u, cells), urls), 1):
            np.add.at(total, idx, sums)
            if k % 50 == 0:
                log.info("HRSL COGs: %d/%d", k, len(urls))
    out = pd.DataFrame({"h3": cells["h3"], "population": total})
    HRSL_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(HRSL_PATH, index=False)
    log.info("HRSL population total %.2f billion", total.sum() / 1e9)
    return out


def _worldcover_tile(lat0: int, lon0: int) -> str:
    ns = f"N{lat0:02d}" if lat0 >= 0 else f"S{-lat0:02d}"
    ew = f"E{lon0:03d}" if lon0 >= 0 else f"W{-lon0:03d}"
    base = load_sources()["esa_worldcover"].base_url
    return f"{base}/ESA_WorldCover_10m_2021_v200_{ns}{ew}_Map.tif"


def _built_area(url: str, cells: gpd.GeoDataFrame) -> tuple[NDArray[np.int64], NDArray[np.float64]]:
    """Built-up area (km²) per cell in one WorldCover tile (empty if the tile does not exist)."""
    try:
        with rasterio.Env(**GDAL_ENV), rasterio.open(f"/vsicurl/{url}") as ds:
            shape = (ds.height // OVERVIEW_FACTOR, ds.width // OVERVIEW_FACTOR)
            arr = ds.read(1, out_shape=shape)
            transform = ds.transform * ds.transform.scale(ds.width / shape[1], ds.height / shape[0])
            b = ds.bounds
    except rasterio.errors.RasterioIOError:
        return np.array([], dtype=np.int64), np.array([])  # ocean-only tiles are not published
    sub = cells.cx[b.left : b.right, b.bottom : b.top]
    if sub.empty:
        return np.array([], dtype=np.int64), np.array([])
    owner = rasterize(
        ((g, i) for i, g in enumerate(sub.geometry)),
        out_shape=shape,
        transform=transform,
        fill=-1,
        dtype="int32",
    )
    lat = transform.f + (np.arange(shape[0]) + 0.5) * transform.e
    px_km2 = (111.32 * abs(transform.e)) * (111.32 * transform.a) * np.cos(np.radians(lat))
    area = np.broadcast_to(px_km2[:, None], shape)
    keep = (owner >= 0) & (arr == WORLDCOVER_BUILT)
    sums = np.bincount(owner[keep], weights=area[keep], minlength=len(sub))
    nz = np.nonzero(sums)[0]
    return sub.index.to_numpy()[nz], sums[nz]


def built_area_h3(cells: gpd.GeoDataFrame, workers: int = 16) -> NDArray[np.float64]:
    """WorldCover built-up area (km²) for the given cells (cached by H3 id)."""
    if BUILT_PATH.exists():
        cached = pd.read_parquet(BUILT_PATH).set_index("h3")["built_km2"]
        if set(cells["h3"]) <= set(cached.index):
            return cached.reindex(cells["h3"]).to_numpy()
    os.environ.update(GDAL_ENV)
    cells = cells.reset_index(drop=True)
    b = cells.geometry.bounds
    tiles = sorted(
        {
            (la, lo)
            for i in range(len(cells))
            for la in range(
                int(np.floor(b.miny[i] / 3) * 3), int(np.floor(b.maxy[i] / 3) * 3) + 1, 3
            )
            for lo in range(
                int(np.floor(b.minx[i] / 3) * 3), int(np.floor(b.maxx[i] / 3) * 3) + 1, 3
            )
        }
    )
    log.info("WorldCover: %d tiles for %d cells", len(tiles), len(cells))
    total = np.zeros(len(cells))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = pool.map(lambda t: _built_area(_worldcover_tile(*t), cells), tiles)
        for k, (idx, sums) in enumerate(jobs, 1):
            np.add.at(total, idx, sums)
            if k % 100 == 0:
                log.info("WorldCover tiles: %d/%d", k, len(tiles))
    BUILT_PATH.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"h3": cells["h3"], "built_km2": total}).to_parquet(BUILT_PATH, index=False)
    return total


def population_h3() -> pd.DataFrame:
    """Population (persons, ~2020) per land H3 cell with its source; cached."""
    if POP_PATH.exists():
        return pd.read_parquet(POP_PATH)
    from haven.indicators.admin import admin_attributes, country_population

    cells = load_grid(habitable_only=False)
    hrsl = hrsl_h3()["population"].to_numpy()
    iso = admin_attributes(cells)["iso3"].to_numpy()
    pop_est = country_population()
    df = pd.DataFrame({"iso3": iso, "hrsl": hrsl})
    coverage = df.groupby("iso3")["hrsl"].sum() / pop_est.reindex(df["iso3"].unique())
    gaps = sorted(coverage[coverage < COVERAGE_MIN].index)
    log.info("HRSL coverage < %.0f%% in %d countries: %s", 100 * COVERAGE_MIN, len(gaps), gaps)
    in_gap = df["iso3"].isin(gaps).to_numpy()
    built = np.zeros(len(cells))
    built[in_gap] = built_area_h3(cells.loc[in_gap])
    population = hrsl.copy()
    source = np.where(in_gap, "worldcover_dasymetric", "hrsl").astype(object)
    land_area = (cells["land_frac"] * cells["area_km2"]).to_numpy()
    for c in gaps:
        sel = iso == c
        weight = built[sel] if built[sel].sum() > 0 else land_area[sel]
        population[sel] = pop_est.get(c, 0.0) * weight / weight.sum()
    out = pd.DataFrame({"h3": cells["h3"], "population": population, "pop_source": source})
    POP_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(POP_PATH, index=False)
    log.info(
        "population total %.2f billion (%.2f billion via dasymetric fallback)",
        population.sum() / 1e9,
        population[in_gap].sum() / 1e9,
    )
    return out
