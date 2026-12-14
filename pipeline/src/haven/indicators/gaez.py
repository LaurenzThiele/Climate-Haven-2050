"""Agricultural suitability (food theme) from FAO/IIASA GAEZ v4.

Indicator: the *best* rain-fed, high-input suitability index among five staple crops (wheat,
maize, wetland rice, soybean, sorghum), 0–10,000. Taking the maximum asks "can this land grow at
least one major staple well?", which is the relevant notion for local food security.

Baseline: CRU TS 3.2 climate, 1981–2010. GAEZ v4's own 2050s projections are CMIP5-based and
lack SSP3-7.0, so the 2050 values are the baseline scaled by ISIMIP3b crop-model yield ratios
(see :mod:`haven.indicators.isimip`).
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio
from numpy.typing import NDArray

from haven.grid.weights import RegularGrid, aggregate_mean
from haven.indicators.hexagg import cached_weights
from haven.paths import RAW_DIR
from haven.sources.http import fetch
from haven.sources.registry import load_sources

log = logging.getLogger(__name__)

CROPS = ("whe", "mze", "rcw", "soy", "srg")
GAEZ_GRID = RegularGrid(west=-180.0, south=-90.0, east=180.0, north=90.0, nx=4320, ny=2160)


def _path(rel: str) -> str:
    base = load_sources()["gaez_v4"].base_url
    return f"{base}/{rel}"


def _read(rel: str) -> NDArray[np.float64]:
    local = fetch(_path(rel), RAW_DIR / "gaez" / rel.replace("/", "__"))
    with rasterio.open(local) as ds:
        if ds.shape != (GAEZ_GRID.ny, GAEZ_GRID.nx):
            raise ValueError(f"unexpected GAEZ grid {ds.shape} for {rel}")
        a = ds.read(1).astype(np.float64)
    # -9 marks ocean. -1 covers land GAEZ excludes from crop modelling (hot and cold deserts,
    # boreal and polar zones: no length of growing period), which is "not suitable" (0), not
    # missing. Treating it as missing would drop food from the score exactly where it is worst
    # (it coincides with the Sahara, Siberia, northern Canada and central Australia).
    a[a == -1] = 0.0
    a[a < 0] = np.nan
    return a


def best_suitability(climate_path: str) -> NDArray[np.float64]:
    """Max suitability index across staple crops for one climate path (``CRUTS32/Hist/8110H``)."""
    with ThreadPoolExecutor(max_workers=len(CROPS)) as pool:
        layers = list(pool.map(lambda c: _read(f"{climate_path}/suHr_{c}.tif"), CROPS))
    stack = np.stack(layers)
    with np.errstate(all="ignore"):
        best = np.nanmax(stack, axis=0)
    return np.asarray(best)


def baseline_suitability_h3() -> NDArray[np.float64]:
    """H3 mean of best-staple suitability for the observed 1981–2010 climate."""
    w = cached_weights("gaez_5min", GAEZ_GRID)
    return aggregate_mean(w, best_suitability("CRUTS32/Hist/8110H"))
