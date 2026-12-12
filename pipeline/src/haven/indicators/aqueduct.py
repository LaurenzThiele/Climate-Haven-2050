"""Water stress (baseline and ~2040) from the WRI Aqueduct Water Stress Projections.

Water stress is the ratio of total water withdrawals to available renewable supply. Raw ratios are
extremely skewed (up to 10⁵ in desert basins), so we use Aqueduct's own 0–5 score transform
(Aqueduct 3.0 technical note): thresholds 10 %, 20 %, 40 % and 80 % map to scores 1, 2, 3 and 4,
log-linearly in between, capped to [0, 5]. Basins labelled "Arid and low water use" receive the
maximum score of 5 (the Aqueduct convention), in both baseline and future.

Scenario mapping (Aqueduct code → our scenario): ``24`` SSP2-RCP4.5 → SSP2-4.5;
``28`` SSP2-RCP8.5 → SSP5-8.5 (same radiative forcing, SSP2 socio-economics). Horizon: 2040.
"""

from __future__ import annotations

import logging

import geopandas as gpd
import numpy as np
import pandas as pd
from numpy.typing import NDArray

from haven.grid.build import load_grid
from haven.grid.weights import RegularGrid, aggregate_mean
from haven.indicators.hexagg import cached_weights, ids_to_values, rasterize_ids
from haven.sources.registry import source_file, unzip

log = logging.getLogger(__name__)

SCENARIO_CODES = {"ssp245": "24", "ssp585": "28"}
ARID_LABEL = "Arid and low water use"
NODATA_LABEL = "No data"
# 2.5 arc-minute helper raster (≈ 4.6 km): ~85 pixels per resolution-4 hexagon.
AQ_GRID = RegularGrid(west=-180.0, south=-90.0, east=180.0, north=90.0, nx=8640, ny=4320)


def water_stress_score(ratio: NDArray[np.floating]) -> NDArray[np.float64]:
    """Aqueduct 0–5 score of a withdrawal-to-supply ratio (10 %→1, 20 %→2, 40 %→3, 80 %→4)."""
    r = np.asarray(ratio, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        score = np.log(r / 0.1) / np.log(2.0) + 1.0
    score = np.clip(score, 0.0, 5.0)
    score[r <= 0] = 0.0
    return score


def basin_scores(basins: pd.DataFrame) -> pd.DataFrame:
    """Baseline and 2040 water-stress scores per basin."""
    out = pd.DataFrame(index=basins.index)
    baselines = []
    for scen, code in SCENARIO_CODES.items():
        fut = basins[f"ws40{code}tr"].to_numpy(dtype=np.float64)
        change = basins[f"ws40{code}cr"].to_numpy(dtype=np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            # A change factor of 0 encodes "undefined change" (near-zero baseline use or arid
            # basins); there we assume no change, i.e. baseline = 2040 value.
            baselines.append(np.where(change > 0, fut / change, fut))
        out[scen] = water_stress_score(fut)
    # Both scenario files share one baseline; average guards against rounding differences.
    base = np.nanmean(np.vstack(baselines), axis=0)
    out["baseline"] = water_stress_score(base)
    label = basins[f"ws40{SCENARIO_CODES['ssp245']}tl"]
    arid = (label == ARID_LABEL).to_numpy()
    nodata = (label == NODATA_LABEL).to_numpy()
    out.loc[arid, :] = 5.0
    out.loc[nodata, :] = np.nan
    return out


def water_stress_h3() -> pd.DataFrame:
    """Area-weighted mean water-stress score per land H3 cell: baseline, ssp245, ssp585."""
    folder = unzip(source_file("aqueduct_projections", "projections"))
    shp = next(folder.rglob("aqueduct_projections_*.shp"))
    cols = ["BasinID"] + [
        f"ws40{c}{k}" for c in SCENARIO_CODES.values() for k in ("tr", "cr", "tl")
    ]
    basins = gpd.read_file(shp, columns=cols)
    scores = basin_scores(basins)
    log.info(
        "Aqueduct: %d basins, %d arid, %d no data",
        len(basins),
        int((scores["baseline"] == 5).sum()),
        int(scores["baseline"].isna().sum()),
    )
    ids = rasterize_ids(basins, AQ_GRID)
    cells = load_grid(habitable_only=False)
    w = cached_weights("aqueduct_2p5min", AQ_GRID, cells)
    out = pd.DataFrame({"h3": cells["h3"]})
    for col in ("baseline", "ssp245", "ssp585"):
        out[col] = aggregate_mean(w, ids_to_values(ids, scores[col].to_numpy()))
    return out
