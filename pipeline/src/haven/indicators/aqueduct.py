"""Water stress (baseline and 2050) from WRI Aqueduct 4.0.

Water stress is the ratio of total water withdrawals to available renewable surface and ground
water supply, expressed on Aqueduct's 0–5 score (thresholds 10 %, 20 %, 40 % and 80 % map to
scores 1, 2, 3 and 4, log-linearly in between). Basins labelled "Arid and low water use" carry
the maximum score of 5, the Aqueduct convention. Aqueduct 4.0 publishes both the score (``_s``)
and the raw ratio (``_r``) per HydroBASINS level-6 catchment; we use the published score.

* Baseline: ``bws_score`` of the 4.0 baseline annual layer (1979–2019 hydrology). The baseline
  table is split by admin units and aquifers, but water stress is constant per catchment
  (``pfaf_id``), so one value per catchment is taken.
* 2050: the 2050 water-stress score of the future annual layer under Aqueduct's three scenarios,
  mapped to ours as ``opt`` → SSP1-2.6, ``bau`` → SSP3-7.0, ``pes`` → SSP5-8.5 (Aqueduct 4.0
  technical note). SSP2-4.5 is not published; it is interpolated between SSP1-2.6 and SSP3-7.0 by
  global warming level (see :mod:`haven.scenarios`).

The future layer comes from a CMIP6-forced model ensemble while the baseline is the
observation-driven run, so the two are not strictly the same model chain. Across catchments the
2050 score correlates with the baseline at r ≈ 0.94 and the median catchment change is 0; we
accept the small methodological step and document it.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
import pyogrio

from haven.grid.build import load_grid
from haven.grid.weights import RegularGrid, aggregate_mean
from haven.indicators.hexagg import cached_weights, ids_to_values, rasterize_ids
from haven.scenarios import interpolate_by_warming
from haven.sources.registry import source_file, unzip

log = logging.getLogger(__name__)

# Aqueduct 4.0 future scenario prefix → our scenario.
AQ_SCENARIOS = {"ssp126": "opt", "ssp370": "bau", "ssp585": "pes"}
NODATA = -9999.0
# 2.5 arc-minute helper raster (≈ 4.6 km): ~85 pixels per resolution-4 hexagon.
AQ_GRID = RegularGrid(west=-180.0, south=-90.0, east=180.0, north=90.0, nx=8640, ny=4320)


def basin_scores(baseline: pd.DataFrame, future: pd.DataFrame) -> pd.DataFrame:
    """Baseline and 2050 water-stress scores (0–5) per catchment, indexed by ``pfaf_id``.

    Args:
        baseline: Columns ``pfaf_id`` and ``bws_score`` (several rows per catchment allowed).
        future: Columns ``pfaf_id`` and ``{opt,bau,pes}50_ws_x_s``.
    """
    base = baseline.groupby("pfaf_id")["bws_score"].first().astype(np.float64)
    base[base <= NODATA] = np.nan
    fut = future.set_index("pfaf_id")
    out = pd.DataFrame(index=fut.index.union(base.index))
    out["baseline"] = base.reindex(out.index)
    for scen, prefix in AQ_SCENARIOS.items():
        v = fut[f"{prefix}50_ws_x_s"].astype(np.float64).reindex(out.index)
        v[v <= NODATA] = np.nan
        out[scen] = v.clip(0.0, 5.0)
    out["ssp245"] = interpolate_by_warming(out["ssp126"], out["ssp370"])
    return out


def _gdb(folder: Path) -> Path:
    return next(p for p in folder.rglob("*.gdb") if p.is_dir())


def water_stress_h3() -> pd.DataFrame:
    """Area-weighted mean water-stress score per land H3 cell for the baseline and each SSP."""
    folder = unzip(source_file("aqueduct40", "water_risk"))
    gdb = _gdb(folder)
    baseline = pyogrio.read_dataframe(
        gdb, layer="baseline_annual", columns=["pfaf_id", "bws_score"], read_geometry=False
    )
    cols = ["pfaf_id"] + [f"{p}50_ws_x_s" for p in AQ_SCENARIOS.values()]
    future = pyogrio.read_dataframe(gdb, layer="future_annual", columns=cols)
    scores = basin_scores(baseline, future).reindex(future["pfaf_id"].to_numpy())
    log.info(
        "Aqueduct 4.0: %d catchments, %d arid/extreme (5), %d without baseline",
        len(scores),
        int((scores["baseline"] == 5).sum()),
        int(scores["baseline"].isna().sum()),
    )
    ids = rasterize_ids(future, AQ_GRID)
    cells = load_grid(habitable_only=False)
    w = cached_weights("aqueduct_2p5min", AQ_GRID, cells)
    out = pd.DataFrame({"h3": cells["h3"]})
    for col in ("baseline", "ssp126", "ssp245", "ssp370", "ssp585"):
        out[col] = aggregate_mean(w, ids_to_values(ids, scores[col].to_numpy()))
    return out
