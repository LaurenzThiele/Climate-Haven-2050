"""Agricultural suitability (food theme) from FAO/IIASA GAEZ v4.

Indicator: the *best* rain-fed, high-input suitability index among five staple crops (wheat,
maize, wetland rice, soybean, sorghum), 0–10,000. Taking the maximum asks "can this land grow at
least one major staple well?", which is the relevant notion for local food security.

Baseline: CRU TS 3.2 climate, 1981–2010. Future: 2050s (2041–2070) for five CMIP5 GCMs (GFDL-ESM2M,
HadGEM2-ES, IPSL-CM5A-LR, MIROC-ESM-CHEM, NorESM1-M) under RCP4.5 (→ SSP2-4.5) and RCP8.5
(→ SSP5-8.5). GAEZ does not publish per-GCM historical simulations, so deltas are computed against
the observation-driven baseline; this is acceptable because the GAEZ GCM climate inputs were
bias-adjusted to observations (ISIMIP2b), but it is a documented deviation from the strict
same-model delta method used for NEX-GDDP indicators.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import rasterio
from numpy.typing import NDArray

from haven.grid.weights import RegularGrid, aggregate_mean
from haven.indicators.hexagg import cached_weights
from haven.paths import RAW_DIR
from haven.sources.http import fetch
from haven.sources.registry import load_sources

log = logging.getLogger(__name__)

CROPS = ("whe", "mze", "rcw", "soy", "srg")
GCMS = ("GFDL-ESM2M", "HadGEM2-ES", "IPSL-CM5A-LR", "MIROC-ESM-CHEM", "NorESM1-M")
RCP_FOR = {"ssp245": "rcp4p5", "ssp585": "rcp8p5"}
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
    # missing; see docs/DECISIONS.md.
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


def suitability_h3() -> dict[str, NDArray[np.float64]]:
    """H3 means of best-staple suitability: ``baseline`` and ``{scenario}__{gcm}`` arrays."""
    w = cached_weights("gaez_5min", GAEZ_GRID)
    out: dict[str, NDArray[np.float64]] = {}
    out["baseline"] = aggregate_mean(w, best_suitability("CRUTS32/Hist/8110H"))
    for scen, rcp in RCP_FOR.items():
        for gcm in GCMS:
            out[f"{scen}__{gcm}"] = aggregate_mean(w, best_suitability(f"{gcm}/{rcp}/2050sH"))
    log.info("GAEZ suitability aggregated: %d layers", len(out))
    return out


def suitability_frame(cells_h3: pd.Series) -> pd.DataFrame:
    """Convenience: suitability layers as a DataFrame keyed by H3 id."""
    data = suitability_h3()
    return pd.DataFrame({"h3": cells_h3.to_numpy(), **data})
