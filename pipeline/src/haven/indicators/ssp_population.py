"""2050 population under the SSPs (ISIMIP3b gridded population, 15′).

ISIMIP3b distributes gridded SSP population (Gao 2017/2020 NCAR spatial projections, rescaled to
the ISIMIP3b national SSP totals) for 2015–2100. Its 2020 map is coarser and differs in detail
from our present-day population layer, so we use it only for *growth*: each cell's present-day
population is multiplied by the SSP growth factor ``P2050 / P2020`` of its 15′ neighbourhood.
Where the SSP grid holds fewer than ``MIN_POP_2020`` people in a cell's footprint in 2020 (so the
ratio is noise), the cell takes its country's growth factor instead.

Scenario → pathway: SSP2-4.5 → SSP2, SSP3-7.0 → SSP3, SSP5-8.5 → SSP5.
"""

from __future__ import annotations

import logging
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
from numpy.typing import NDArray

from haven.grid.weights import RegularGrid
from haven.indicators.hexagg import cached_weights
from haven.paths import INTERIM_DIR
from haven.sources.registry import load_sources
from haven.sources.remotezip import RangeFile

log = logging.getLogger(__name__)

SSP_OF = {"ssp245": "ssp2", "ssp370": "ssp3", "ssp585": "ssp5"}
YEARS = (2020, 2050)
FIRST_YEAR = 2015
MIN_POP_2020 = 500.0
GROWTH_CLIP = (0.1, 10.0)
POP_GRID = RegularGrid(west=-180.0, south=-90.0, east=180.0, north=90.0, nx=1440, ny=720)
CACHE_DIR: Path = INTERIM_DIR / "ssp_population"


def ssp_fields(scenario: str) -> dict[int, NDArray[np.float32]]:
    """Gridded SSP population for 2020 and 2050 (people per 15′ pixel), cached."""
    ssp = SSP_OF[scenario]
    out: dict[int, NDArray[np.float32]] = {}
    cache = {y: CACHE_DIR / f"{ssp}_{y}.npy" for y in YEARS}
    if all(p.exists() for p in cache.values()):
        return {y: np.load(p) for y, p in cache.items()}
    url = load_sources()["ssp_population"].files[ssp]
    with h5py.File(RangeFile(url, block=1024 * 1024), "r") as f:
        units = f["time"].attrs["units"]
        units = units.decode() if isinstance(units, bytes) else str(units)
        if not units.startswith(f"years since {FIRST_YEAR}"):
            raise ValueError(f"unexpected time units {units!r}")
        if not f["lat"][0] > f["lat"][-1]:
            raise ValueError("expected north-to-south latitudes")
        for y in YEARS:
            a = f["total-population"][y - FIRST_YEAR].astype(np.float64)
            a[a > 1e19] = np.nan
            out[y] = a.astype(np.float32)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for y, p in cache.items():
        np.save(p, out[y])
    return out


def growth_factors(
    p2020: NDArray[np.float64], p2050: NDArray[np.float64], country: NDArray[np.object_]
) -> NDArray[np.float64]:
    """Per-cell P2050/P2020 with a national fallback where the 2020 footprint is near-empty."""
    with np.errstate(divide="ignore", invalid="ignore"):
        g = p2050 / p2020
    reliable = np.isfinite(g) & (p2020 >= MIN_POP_2020)
    df = pd.DataFrame({"c": country, "a": np.nan_to_num(p2020), "b": np.nan_to_num(p2050)})
    nat = df.groupby("c")[["a", "b"]].transform("sum")
    with np.errstate(divide="ignore", invalid="ignore"):
        g_nat = (nat["b"] / nat["a"]).to_numpy()
    world = np.nansum(p2050) / np.nansum(p2020)
    g_nat = np.where(np.isfinite(g_nat) & (nat["a"].to_numpy() > 0), g_nat, world)
    return np.clip(np.where(reliable, g, g_nat), *GROWTH_CLIP)


def population_2050(
    population_today: NDArray[np.float64], country: NDArray[np.object_], scenarios: list[str]
) -> dict[str, NDArray[np.float64]]:
    """Present-day population scaled by SSP growth to 2050, per scenario (land cells)."""
    w = cached_weights("ssp_pop_15min", POP_GRID)
    # Weights are overlap areas (km²): W @ (people / pixel area) = people in each cell footprint.
    px_area = np.repeat(POP_GRID.cell_area_km2(), POP_GRID.nx)
    out = {}
    for s in scenarios:
        f = ssp_fields(s)
        a = w @ (np.nan_to_num(f[YEARS[0]].astype(np.float64)).ravel() / px_area)
        b = w @ (np.nan_to_num(f[YEARS[1]].astype(np.float64)).ravel() / px_area)
        g = growth_factors(a, b, country)
        out[s] = np.nan_to_num(population_today) * g
        log.info(
            "SSP population %s: world %.2f bn today → %.2f bn in 2050 (land cells)",
            s,
            np.nansum(population_today) / 1e9,
            out[s].sum() / 1e9,
        )
    return out
