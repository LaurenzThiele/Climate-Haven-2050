"""Run the scoring model over the processed tables and produce rankings.

Outputs:

* ``data/processed/h3_r4_scores.parquet`` — per cell: normalised indicators and Haven, Change and
  Combined scores for every preset and scenario.
* ``data/processed/rankings/{preset}__{scenario}__{cells|regions|countries|declines}.csv``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from haven.config import IndicatorSpec, load_climate, load_indicators
from haven.paths import PROCESSED_DIR
from haven.regions import Regions, load_regions
from haven.score.model import (
    PooledScale,
    ScoringConfig,
    combined_score,
    goodness,
    load_scoring,
    percentile_rank,
    theme_weights,
    weighted_score,
)
from haven.tables import BASELINE_PATH, FUTURE_PATH

log = logging.getLogger(__name__)

SCORES_PATH: Path = PROCESSED_DIR / "h3_r4_scores.parquet"
RANKINGS_DIR: Path = PROCESSED_DIR / "rankings"
Array = NDArray[np.float64]


@dataclass
class ScoreInputs:
    """Normalised indicator matrices shared by every preset."""

    base: pd.DataFrame
    indicators: list[IndicatorSpec]
    scenarios: list[str]
    scales: dict[str, PooledScale] = field(default_factory=dict)
    n_today: Array = field(default_factory=lambda: np.empty((0, 0)))
    n_future: dict[str, Array] = field(default_factory=dict)
    adaptive: Array = field(default_factory=lambda: np.empty(0))

    def normalise(self, ind: IndicatorSpec, values: NDArray[np.floating]) -> Array:
        """Map raw values of ``ind`` onto its pooled 0–1 scale."""
        return self.scales[ind.id].transform(goodness(values, ind))


def load_inputs() -> ScoreInputs:
    """Read the processed tables and fit pooled scales for every scored indicator."""
    base = pd.read_parquet(BASELINE_PATH)
    fut = pd.read_parquet(FUTURE_PATH)
    if not (base["h3"].to_numpy() == fut["h3"].to_numpy()).all():
        raise ValueError("baseline and future tables are not aligned")
    df = pd.concat([base, fut.drop(columns="h3")], axis=1)
    scenarios = load_climate().periods["future"].scenarios
    inds = load_indicators().scored
    si = ScoreInputs(base=df, indicators=inds, scenarios=scenarios)
    rows_today: list[Array] = []
    rows_fut: dict[str, list[Array]] = {s: [] for s in scenarios}
    for ind in inds:
        b = df[f"{ind.id}__base"].to_numpy()
        f = {s: df[f"{ind.id}__{s}__p50"].to_numpy() for s in scenarios}
        pool = np.concatenate([goodness(b, ind), *[goodness(v, ind) for v in f.values()]])
        si.scales[ind.id] = PooledScale.fit(pool)
        rows_today.append(si.normalise(ind, b))
        for s in scenarios:
            rows_fut[s].append(si.normalise(ind, f[s]))
    si.n_today = np.vstack(rows_today)
    si.n_future = {s: np.vstack(r) for s, r in rows_fut.items()}
    si.adaptive = adaptive_capacity(df, load_scoring().adaptive_capacity.source)
    return si


def adaptive_capacity(df: pd.DataFrame, source: str) -> Array:
    """Percentile rank (0–1) of the chosen adaptive-capacity measure of each cell's country."""
    if source == "ndgain_readiness":
        from haven.indicators.ndgain import readiness_by_iso3

        r = df["iso3"].map(readiness_by_iso3()).to_numpy(dtype=np.float64)
        return percentile_rank(r)
    gdp = df["gdp_pc_usd"].to_numpy(dtype=np.float64)
    return percentile_rank(np.log(np.where(gdp > 0, gdp, np.nan)))


def preset_scores(
    si: ScoreInputs, cfg: ScoringConfig, weights: dict[str, float]
) -> dict[str, Array]:
    """Haven (today and per scenario), Change and Combined scores for one weight set."""
    w = theme_weights(si.indicators, weights)
    out = {"haven_today": weighted_score(si.n_today, w)}
    for s in si.scenarios:
        h = weighted_score(si.n_future[s], w)
        ch = h - out["haven_today"]
        out[f"haven_{s}"] = h
        out[f"change_{s}"] = ch
        out[f"combined_{s}"] = combined_score(
            h, ch, cfg.blend, si.adaptive, cfg.adaptive_capacity.strength
        )
    return out


def weighted_group_mean(df: pd.DataFrame, key: str, cols: list[str]) -> pd.DataFrame:
    """Population-weighted mean of ``cols`` by ``key`` (area-weighted for groups without people)."""
    pop = df["population"].fillna(0.0).to_numpy()
    area = (df["area_km2"] * df["land_frac"]).to_numpy()
    tot_pop = df.groupby(key)["population"].transform("sum").to_numpy()
    w = np.where(tot_pop > 0, pop, area)
    parts = {"population": df.groupby(key)["population"].sum(), "n_cells": df.groupby(key).size()}
    for c in cols:
        v = df[c].to_numpy()
        ok = np.isfinite(v)
        num = pd.Series(np.where(ok, v * w, 0.0)).groupby(df[key].to_numpy()).sum()
        den = pd.Series(np.where(ok, w, 0.0)).groupby(df[key].to_numpy()).sum()
        parts[c] = num / den.replace(0, np.nan)
    return pd.DataFrame(parts)


def region_table(
    df: pd.DataFrame, regions: Regions, cols: list[str], country_names: pd.Series
) -> pd.DataFrame:
    """Population-weighted means of ``cols`` per ADM1 region (cells split by population share)."""
    pop = df["population"].to_numpy(dtype=np.float64)
    u = regions.units
    out = pd.DataFrame(
        {
            "shape_id": u["shape_id"].to_numpy(),
            "region": u["name"].to_numpy(),
            "iso3": u["iso3"].to_numpy(),
            "country": u["iso3"].map(country_names).to_numpy(),
            "population": regions.population(pop),
        }
    )
    for c in cols:
        out[c] = regions.aggregate(df[c].to_numpy(), pop)
    return out


def rankings(
    scores: pd.DataFrame,
    base: pd.DataFrame,
    preset: str,
    scen: str,
    cfg: ScoringConfig,
    adm1: Regions,
) -> None:
    """Write cell, region, country and decline rankings for one preset and scenario."""
    rc = cfg.rankings
    cols = [f"combined_{scen}", f"haven_{scen}", f"change_{scen}", "haven_today"]
    # Rankings are about 2050: filter places and weight regions/countries by 2050 population.
    pop_col = f"population_2050_{scen}"
    base = base.assign(population_today=base["population"])
    if pop_col in base.columns:
        base = base.assign(population=base[pop_col])
    df = pd.concat(
        [
            base[
                [
                    "h3",
                    "lat",
                    "lon",
                    "population",
                    "population_today",
                    "area_km2",
                    "land_frac",
                    "place",
                    "place_country",
                    "country",
                    "iso3",
                    "region",
                    "region_code",
                ]
            ],
            scores[[f"{preset}__{c}" for c in cols]].set_axis(cols, axis=1),
        ],
        axis=1,
    )
    RANKINGS_DIR.mkdir(parents=True, exist_ok=True)
    stem = RANKINGS_DIR / f"{preset}__{scen}"
    places = df[df["population"] >= rc.min_population]

    def one_per_place(d: pd.DataFrame) -> pd.DataFrame:
        # Several cells can share the nearest named place; keep each place's first (best) cell.
        named = d["place"].notna()
        dup = d.duplicated(["place", "place_country"]) & named
        return d[~dup]

    top = one_per_place(places.sort_values(cols[0], ascending=False)).head(rc.top_n)
    top.insert(0, "rank", np.arange(1, len(top) + 1))
    top.to_csv(f"{stem}__cells.csv", index=False, float_format="%.4f")
    dec = one_per_place(places.sort_values(cols[2])).head(rc.top_n)
    dec.insert(0, "rank", np.arange(1, len(dec) + 1))
    dec.to_csv(f"{stem}__declines.csv", index=False, float_format="%.4f")
    country_names = df.groupby("iso3")["country"].first()
    reg = region_table(df, adm1, cols, country_names).sort_values(cols[0], ascending=False)
    reg = reg[reg["population"] >= rc.min_population]
    reg.insert(0, "rank", np.arange(1, len(reg) + 1))
    reg.to_csv(f"{stem}__regions.csv", index=False, float_format="%.4f")
    cty = weighted_group_mean(df, "iso3", cols)
    cty = df.groupby("iso3")[["country"]].first().join(cty)
    cty = cty[cty["population"] >= rc.min_country_population].sort_values(cols[0], ascending=False)
    cty.insert(0, "rank", np.arange(1, len(cty) + 1))
    cty.reset_index().to_csv(f"{stem}__countries.csv", index=False, float_format="%.4f")


def run_scoring() -> pd.DataFrame:
    """Score every preset and scenario; write scores and rankings."""
    cfg = load_scoring()
    si = load_inputs()
    out: dict[str, Array] = {"h3": si.base["h3"].to_numpy()}
    for k, ind in enumerate(si.indicators):
        out[f"n__{ind.id}__base"] = si.n_today[k]
        for s in si.scenarios:
            out[f"n__{ind.id}__{s}"] = si.n_future[s][k]
    out["adaptive_capacity"] = si.adaptive
    for name, preset in cfg.presets.items():
        for col, vals in preset_scores(si, cfg, preset.weights).items():
            out[f"{name}__{col}"] = vals
    scores = pd.DataFrame(out)
    scores.to_parquet(SCORES_PATH, index=False)
    adm1 = load_regions()["adm1"]
    for name in cfg.presets:
        for s in si.scenarios:
            rankings(scores, si.base, name, s, cfg, adm1)
    log.info("scores written for %d presets × %d scenarios", len(cfg.presets), len(si.scenarios))
    return scores
