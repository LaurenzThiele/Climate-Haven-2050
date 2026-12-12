"""Plausibility checks on the processed indicator tables.

Each check encodes a piece of physical or geographical common sense (e.g. the Gulf has many more
hot days than Northern Europe). They are run after every build and are also exercised in tests on
synthetic data. Failures raise :class:`PlausibilityError` with the offending numbers.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import h3
import numpy as np
import pandas as pd

from haven.config import load_indicators

log = logging.getLogger(__name__)

PLACES: dict[str, tuple[float, float]] = {
    "Riyadh": (24.71, 46.68),
    "Jacobabad": (28.28, 68.44),
    "Delhi": (28.61, 77.21),
    "Kolkata": (22.57, 88.36),
    "London": (51.51, -0.13),
    "Oslo": (59.91, 10.75),
    "Moscow": (55.76, 37.62),
    "Singapore": (1.35, 103.82),
    "Amsterdam": (52.37, 4.90),
    "Dhaka": (23.81, 90.41),
    "Denver": (39.74, -104.99),
    "Phoenix": (33.45, -112.07),
    "Katherine": (-14.47, 132.26),  # tropical savanna, northern Australia
    "Reykjavik": (64.15, -21.94),
}


class PlausibilityError(AssertionError):
    """An indicator value violates a plausibility expectation."""


@dataclass(frozen=True)
class Expectation:
    """``column`` at ``place`` must satisfy ``op`` against ``value`` (or another place)."""

    column: str
    place: str
    op: str
    value: float | str


EXPECTATIONS = [
    Expectation("hot_days__base", "Riyadh", ">", 100),
    Expectation("hot_days__base", "Jacobabad", ">", 100),
    Expectation("hot_days__base", "London", "<", 2),
    Expectation("hot_days__base", "Oslo", "<", 1),
    Expectation("hot_days__base", "Riyadh", ">", "Moscow"),
    Expectation("humid_heat_days__base", "Kolkata", ">", "Riyadh"),
    Expectation("tropical_nights__base", "Singapore", ">", 300),
    Expectation("frost_days__base", "Moscow", ">", 100),
    Expectation("frost_days__base", "Singapore", "==", 0),
    Expectation("mean_temp__base", "Singapore", ">", 25),
    Expectation("mean_temp__base", "Oslo", "<", 8),
    Expectation("water_stress__base", "Riyadh", ">", 4),
    Expectation("water_stress__base", "Oslo", "<", 1),
    Expectation("coastal_exposure__base", "Amsterdam", ">", 0.3),
    Expectation("coastal_exposure__base", "Dhaka", ">", "Denver"),
    Expectation("coastal_exposure__base", "Denver", "==", 0),
    Expectation("dry_spells__base", "Riyadh", ">", "London"),
    # Fire models: tropical savanna burns far more than temperate Europe or deserts.
    Expectation("burned_area__base", "Katherine", ">", 5),
    Expectation("burned_area__base", "London", "<", 1),
    Expectation("burned_area__base", "Katherine", ">", "Riyadh"),
    # Crowding: a megacity is denser than Iceland.
    Expectation("pop_density__base", "Dhaka", ">", "Reykjavik"),
]


def cell_value(df: pd.DataFrame, column: str, lat: float, lon: float, res: int = 4) -> float:
    """Value of ``column`` in the cell containing (lat, lon); NaN if the cell is not in ``df``."""
    cell = h3.latlng_to_cell(lat, lon, res)
    row = df.loc[df["h3"] == cell, column]
    return float(row.iloc[0]) if len(row) else float("nan")


def run_place_checks(df: pd.DataFrame) -> list[str]:
    """Evaluate all expectations whose column is present; return a list of human-readable passes."""
    passed: list[str] = []
    failures: list[str] = []
    for e in EXPECTATIONS:
        if e.column not in df.columns:
            continue
        a = cell_value(df, e.column, *PLACES[e.place])
        b = (
            cell_value(df, e.column, *PLACES[e.value])
            if isinstance(e.value, str)
            else float(e.value)
        )
        ok = {"<": a < b, ">": a > b, "==": bool(np.isclose(a, b))}[e.op]
        ref = f"{e.value}={b:.3g}" if isinstance(e.value, str) else f"{e.value}"
        msg = f"{e.column}: {e.place}={a:.3g} {e.op} {ref}"
        (passed if ok else failures).append(msg)
    if failures:
        raise PlausibilityError("plausibility checks failed:\n  " + "\n  ".join(failures))
    return passed


def run_range_checks(df: pd.DataFrame, max_missing: float = 0.05) -> dict[str, float]:
    """Bounds and completeness of every indicator column; returns missing share per column."""
    reg = load_indicators()
    problems: list[str] = []
    missing: dict[str, float] = {}
    for ind in reg.indicators:
        cols = [
            c
            for c in df.columns
            if c.startswith(f"{ind.id}__") and not c.endswith(("__agree", "__delta"))
        ]
        for col in cols:
            v = df[col].to_numpy(dtype=np.float64)
            miss = float(np.mean(~np.isfinite(v)))
            missing[col] = miss
            if miss > max_missing:
                problems.append(f"{col}: {miss:.1%} missing (> {max_missing:.0%})")
            if ind.bounds is not None:
                lo, hi = ind.bounds
                bad = np.isfinite(v) & ((v < lo - 1e-9) | (v > hi + 1e-9))
                if bad.any():
                    problems.append(f"{col}: {int(bad.sum())} values outside [{lo}, {hi}]")
    if problems:
        raise PlausibilityError("range checks failed:\n  " + "\n  ".join(problems))
    return missing


def summary_table(df: pd.DataFrame) -> pd.DataFrame:
    """Distribution summary of each indicator column (for docs)."""
    rows = []
    reg = load_indicators()
    for ind in reg.indicators:
        for col in [c for c in df.columns if c.startswith(f"{ind.id}__")]:
            v = df[col].to_numpy(dtype=np.float64)
            f = v[np.isfinite(v)]
            if f.size == 0:
                continue
            rows.append(
                {
                    "column": col,
                    "units": ind.units,
                    "missing_pct": round(100 * (1 - f.size / v.size), 2),
                    "min": f.min(),
                    "p05": np.percentile(f, 5),
                    "median": np.median(f),
                    "p95": np.percentile(f, 95),
                    "max": f.max(),
                }
            )
    return pd.DataFrame(rows)
