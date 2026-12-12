"""Evaluation of the Aqueduct 4.0 water-stress change against ISIMIP3b runoff projections.

Aqueduct 4.0's 2050 projections come from one hydrological model (PCR-GLOBWB 2) with sector
demand projections. As an independent check on the *supply side* we compare the direction of
Aqueduct's SSP3-7.0 ("business as usual") water-stress change with the ISIMIP3b multi-model
change in total runoff (3 hydrological models × 5 GCMs, fixed 2015 water use): where runoff
falls, stress should rise, and vice versa. Demand growth also raises stress in Aqueduct, so
perfect agreement is not expected; the check flags where the two disagree on supply.

This is evaluation only: ISIMIP runoff does not enter the scores.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from haven.paths import PROCESSED_DIR
from haven.tables import BASELINE_PATH, FUTURE_PATH

log = logging.getLogger(__name__)

WATER_EVAL_PATH: Path = PROCESSED_DIR / "validation_water_isimip.csv"
STRESS_TOL = 0.25  # score points: smaller Aqueduct changes count as "no change"
RUNOFF_TOL = 0.05  # 5 % runoff change


def run_water_evaluation(scenario: str = "ssp370") -> pd.DataFrame:
    """Sign agreement and rank correlation between stress change and runoff change."""
    from haven.grid.build import load_grid
    from haven.indicators.isimip import runoff_ratios

    base = pd.read_parquet(BASELINE_PATH, columns=["h3", "lat", "water_stress__base"])
    fut = pd.read_parquet(FUTURE_PATH, columns=["h3", f"water_stress__{scenario}__p50"])
    grid = load_grid(habitable_only=False)[["h3"]].reset_index(drop=True)
    ratios = runoff_ratios(scenario)
    members = np.vstack(list(ratios.values()))
    with np.errstate(all="ignore"):
        med = np.nanmedian(members, axis=0) - 1.0
        agree = np.mean(np.sign(members - 1.0) == np.sign(med)[None, :], axis=0)
    runoff = grid.assign(runoff_change=med, runoff_agree=agree)
    df = base.merge(fut, on="h3").merge(runoff, on="h3", how="left")
    d_ws = (df[f"water_stress__{scenario}__p50"] - df["water_stress__base"]).to_numpy()
    d_q = df["runoff_change"].to_numpy()
    ok = np.isfinite(d_ws) & np.isfinite(d_q)
    rows = []
    for name, sel in [
        ("all habitable cells", ok),
        (
            "cells with baseline stress ≥ 2 (medium-high or worse)",
            ok & (df["water_stress__base"].to_numpy() >= 2),
        ),
        ("cells where ≥ 80 % of runoff members agree", ok & (df["runoff_agree"].to_numpy() >= 0.8)),
    ]:
        both = sel & (np.abs(d_ws) >= STRESS_TOL) & (np.abs(d_q) >= RUNOFF_TOL)
        consistent = np.sign(d_ws[both]) == -np.sign(d_q[both])
        rho = spearmanr(d_ws[sel], -d_q[sel]).statistic if sel.sum() > 2 else np.nan
        rows.append(
            {
                "subset": name,
                "n_cells": int(sel.sum()),
                "n_both_change": int(both.sum()),
                "share_consistent": float(consistent.mean()) if both.any() else np.nan,
                "spearman_stress_vs_minus_runoff": float(rho),
                "median_runoff_change": float(np.nanmedian(d_q[sel])),
                "median_stress_change": float(np.nanmedian(d_ws[sel])),
            }
        )
    out = pd.DataFrame(rows)
    out.to_csv(WATER_EVAL_PATH, index=False, float_format="%.3f")
    log.info("Aqueduct vs ISIMIP3b runoff (%s):\n%s", scenario, out.to_string(index=False))
    return out
