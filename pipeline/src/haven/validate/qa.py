"""QA driver: figures for every indicator, summary statistics and plausibility checks."""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from haven.config import load_climate, load_indicators
from haven.paths import PROCESSED_DIR
from haven.tables import BASELINE_PATH, FUTURE_PATH
from haven.validate.checks import run_place_checks, run_range_checks, summary_table
from haven.validate.maps import hex_map

log = logging.getLogger(__name__)

QA_DIR = PROCESSED_DIR / "qa"  # local QA maps, not committed
SOURCE_NOTE = "Climate Haven 2050, H3 resolution 4"


def _cmap(direction: str) -> str:
    # Sequential palettes where darker = more of the quantity. "magma_r"/"viridis" are perceptually
    # uniform and colour-blind safe.
    return "magma_r" if direction == "lower_is_better" else "viridis"


def run_qa(*, include_future: bool = True) -> None:
    """Render QA maps, write summary tables and run plausibility checks."""
    reg = load_indicators()
    base = pd.read_parquet(BASELINE_PATH)
    df = base
    clim = load_climate()
    scenarios = clim.periods["future"].scenarios
    period = clim.periods["baseline"]
    if include_future and FUTURE_PATH.exists():
        df = base.merge(pd.read_parquet(FUTURE_PATH), on="h3", how="left")
    passes = run_place_checks(df)
    for p in passes:
        log.info("check ok: %s", p)
    missing = run_range_checks(df)
    worst = max(missing.items(), key=lambda kv: kv[1]) if missing else ("-", 0.0)
    log.info("range checks ok; worst missing share %s = %.2f%%", worst[0], 100 * worst[1])
    summ = summary_table(df)
    tag = "future" if include_future else "baseline"
    summ.to_csv(PROCESSED_DIR / f"summary_{tag}.csv", index=False, float_format="%.4g")
    cells = df["h3"].to_numpy()
    for ind in reg.indicators:
        col = f"{ind.id}__base"
        if col not in df:
            continue
        vals = df[col].to_numpy(dtype=np.float64)
        hi = float(np.nanpercentile(vals, 99))
        hex_map(
            cells,
            vals,
            title=f"{ind.name} — baseline",
            units=ind.units,
            subtitle=f"{period.start}–{period.end}",
            cmap=_cmap(ind.direction),
            vmin=float(np.nanmin(vals)),
            vmax=hi,
            path=QA_DIR / f"{ind.id}_baseline.png",
            source=SOURCE_NOTE,
        )
        if not include_future:
            continue
        for s in scenarios:
            dcol = f"{ind.id}__{s}__delta"
            if dcol not in df:
                continue
            d = df[dcol].to_numpy(dtype=np.float64)
            m = float(np.nanpercentile(np.abs(d), 98)) or 1.0
            label = load_climate().scenarios[s].label
            hex_map(
                cells,
                d,
                title=f"{ind.name} — change by 2041–2060, {label}",
                units=f"Δ {ind.units} (ensemble median)",
                diverging=True,
                vmin=-m,
                vmax=m,
                cmap="RdBu_r" if ind.direction == "lower_is_better" else "RdBu",
                path=QA_DIR / f"{ind.id}_{s}_delta.png",
                source=SOURCE_NOTE,
            )
    log.info("QA figures written to %s", QA_DIR)
