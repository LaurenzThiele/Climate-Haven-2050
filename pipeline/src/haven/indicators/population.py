"""Present-day population per H3 cell: HRSL where available, ISIMIP3b 2020 grid elsewhere.

**HRSL** (Meta/CIESIN, ~2020) is a 1″ (~30 m) global mosaic of 237 COGs. Each COG is read at its
32× overview (~1 km); overview pixel sums preserve the full-resolution totals (verified), so
summing overview pixels by H3 cell gives cell totals. Pixels go to the cell containing their centre.

**Gaps.** HRSL has (almost) no coverage of several large countries (China, Russia, Canada,
Australia, Iran, Myanmar, Sudan, Ukraine, ...). For every country where HRSL captures < 50 % of the
Natural Earth population estimate (``POP_EST``, ~2019), cells take their 2020 population from the
ISIMIP3b gridded population (15′, census-calibrated), aggregated with exact area weights. An
earlier built-up-area (ESA WorldCover) allocation placed far too many people on the built-up North
China Plain and too few in Sichuan (D41). The ``pop_source`` column records which method was used.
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
from haven.grid.weights import RegularGrid
from haven.indicators.dem import GDAL_ENV
from haven.paths import INTERIM_DIR, RAW_DIR
from haven.sources.http import fetch
from haven.sources.registry import load_sources

log = logging.getLogger(__name__)

POP_PATH: Path = INTERIM_DIR / "population" / "population_h3.parquet"
HRSL_GRID_DIR: Path = INTERIM_DIR / "population"
HRSL_PATH: Path = INTERIM_DIR / "population" / "hrsl_h3.parquet"
OVERVIEW_FACTOR = 32
COVERAGE_MIN = 0.5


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


def _cog_grid_sums(
    url: str, grid: RegularGrid
) -> tuple[NDArray[np.int64], NDArray[np.float64]]:
    """HRSL overview pixels of one COG summed onto ``grid`` (flat, north-up), by pixel centre."""
    with rasterio.Env(**GDAL_ENV), rasterio.open(f"/vsicurl/{url}") as ds:
        if OVERVIEW_FACTOR not in ds.overviews(1):
            raise RuntimeError(f"{url} lacks a {OVERVIEW_FACTOR}x overview")
        shape = (ds.height // OVERVIEW_FACTOR, ds.width // OVERVIEW_FACTOR)
        arr = ds.read(1, out_shape=shape).astype(np.float64)
        t = ds.transform * ds.transform.scale(ds.width / shape[1], ds.height / shape[0])
    rows, cols = np.nonzero(np.isfinite(arr) & (arr > 0))
    lon = t.c + (cols + 0.5) * t.a
    lat = t.f + (rows + 0.5) * t.e
    gc = np.clip(((lon - grid.west) / grid.dx).astype(np.int64), 0, grid.nx - 1)
    gr = np.clip(((grid.north - lat) / grid.dy).astype(np.int64), 0, grid.ny - 1)
    flat = gr * grid.nx + gc
    uniq, inv = np.unique(flat, return_inverse=True)
    return uniq, np.bincount(inv, weights=arr[rows, cols])


def hrsl_grid(grid: RegularGrid, name: str, workers: int = 16) -> NDArray[np.float64]:
    """HRSL people per pixel of a regular lat/lon grid (flat, north-up), cached as ``.npy``."""
    path = HRSL_GRID_DIR / f"hrsl_{name}.npy"
    if path.exists():
        return np.asarray(np.load(path), dtype=np.float64)
    os.environ.update(GDAL_ENV)
    total = np.zeros(grid.nx * grid.ny)
    urls = cog_urls()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for k, (idx, sums) in enumerate(pool.map(lambda u: _cog_grid_sums(u, grid), urls), 1):
            np.add.at(total, idx, sums)
            if k % 50 == 0:
                log.info("HRSL COGs on %s: %d/%d", name, k, len(urls))
    path.parent.mkdir(parents=True, exist_ok=True)
    np.save(path, total.astype(np.float32))
    log.info("HRSL on %s: %.2f billion people", name, total.sum() / 1e9)
    return total


def isimip_population_2020(cells: gpd.GeoDataFrame) -> NDArray[np.float64]:
    """People per land cell in 2020 from the ISIMIP3b gridded population (15′)."""
    from haven.indicators.hexagg import cached_weights
    from haven.indicators.ssp_population import POP_GRID, YEARS, ssp_fields

    w = cached_weights("ssp_pop_15min", POP_GRID, cells)
    px_area = np.repeat(POP_GRID.cell_area_km2(), POP_GRID.nx)
    # 2020 is shared history in every SSP file.
    p = np.nan_to_num(ssp_fields("ssp245")[YEARS[0]].astype(np.float64)).ravel()
    return np.asarray(w @ (p / px_area), dtype=np.float64)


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
    population = hrsl.copy()
    population[in_gap] = isimip_population_2020(cells)[in_gap]
    source = np.where(in_gap, "isimip_2020", "hrsl").astype(object)
    out = pd.DataFrame({"h3": cells["h3"], "population": population, "pop_source": source})
    POP_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(POP_PATH, index=False)
    log.info(
        "population total %.2f billion (%.2f billion from the ISIMIP3b grid)",
        population.sum() / 1e9,
        population[in_gap].sum() / 1e9,
    )
    return out
