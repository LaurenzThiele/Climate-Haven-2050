"""Rank stability under climate-model uncertainty and weight uncertainty; indicator redundancy.

* **Model uncertainty.** The scores are recomputed with each NEX-GDDP ensemble member's own 2050
  values for the NEX indicators (non-NEX indicators keep their central estimate). For each cell
  we report the share of models that place it in the global top 10 % of the Combined score, and the
  spread (standard deviation) of its Combined score across models. The same is done for
  population-weighted admin-1 regions.
* **Weight uncertainty.** Theme weights are drawn from a Dirichlet distribution centred on the
  Balanced preset (α = concentration × weights) and the share of draws placing each cell in the
  top 10 % is recorded.
* **Redundancy.** Spearman correlations between the baseline indicators flag double counting.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from scipy.stats import spearmanr

from haven.paths import PROCESSED_DIR
from haven.score.model import (
    ScoringConfig,
    combined_score,
    load_scoring,
    theme_weights,
    weighted_score,
)
from haven.score.pipeline import ScoreInputs, load_inputs, weighted_group_mean
from haven.tables import MODELS_PATH

log = logging.getLogger(__name__)

UNCERTAINTY_PATH: Path = PROCESSED_DIR / "h3_r4_uncertainty.parquet"
REGION_STABILITY_PATH: Path = PROCESSED_DIR / "region_model_stability.csv"
CORR_PATH: Path = PROCESSED_DIR / "indicator_correlation.csv"
Array = NDArray[np.float64]


def top_mask(values: Array, share: float) -> NDArray[np.bool_]:
    """Cells whose value is in the top ``share`` of finite values."""
    ok = np.isfinite(values)
    if not ok.any():
        return np.zeros(values.shape, dtype=bool)
    cut = np.quantile(values[ok], 1.0 - share)
    return ok & (values >= cut)


def per_model_combined(
    si: ScoreInputs, cfg: ScoringConfig, weights: dict[str, float], scen: str
) -> tuple[list[str], Array, Array]:
    """Combined score and Haven change for each NEX model (rows) in scenario ``scen``."""
    models_df = pd.read_parquet(MODELS_PATH)
    first = next(i.id for i in si.indicators if i.method == "nex_ensemble")
    models = sorted(
        c.split("__")[2] for c in models_df.columns if c.startswith(f"{first}__{scen}__")
    )
    w = theme_weights(si.indicators, weights)
    h_today = weighted_score(si.n_today, w)
    out = np.empty((len(models), len(si.base)))
    changes = np.empty_like(out)
    for k, m in enumerate(models):
        rows = []
        for j, ind in enumerate(si.indicators):
            col = f"{ind.id}__{scen}__{m}"
            rows.append(
                si.normalise(ind, models_df[col].to_numpy())
                if col in models_df
                else si.n_future[scen][j]
            )
        h = weighted_score(np.vstack(rows), w)
        out[k] = combined_score(
            h, h - h_today, cfg.blend, si.adaptive, cfg.adaptive_capacity.strength
        )
        changes[k] = h - h_today
    return models, out, changes


def dirichlet_weights(
    cfg: ScoringConfig, themes: list[str], rng: np.random.Generator
) -> list[dict[str, float]]:
    """Theme-weight draws centred on the default preset.

    Themes the preset switches off (weight 0, e.g. population pressure) stay at 0: a Dirichlet
    needs positive concentrations, and "off" is a modelling choice, not an uncertain weight.
    """
    centre = cfg.presets[cfg.default_preset].weights
    on = [t for t in themes if centre.get(t, 0.0) > 0]
    alpha = np.array([centre[t] for t in on]) * cfg.uncertainty.dirichlet_concentration
    draws = rng.dirichlet(alpha, size=cfg.uncertainty.n_weight_samples)
    return [{t: float(dict(zip(on, d, strict=True)).get(t, 0.0)) for t in themes} for d in draws]


def run_uncertainty() -> pd.DataFrame:
    """Compute model and weight rank stability plus indicator correlations."""
    cfg = load_scoring()
    si = load_inputs()
    share = cfg.rankings.top_share
    preset = cfg.presets[cfg.default_preset].weights
    out = pd.DataFrame({"h3": si.base["h3"]})
    region_rows = []
    themes: list[str] = sorted({str(i.theme) for i in si.indicators})
    rng = np.random.default_rng(cfg.uncertainty.seed)
    draws = dirichlet_weights(cfg, themes, rng)
    for s in si.scenarios:
        models, comb, changes = per_model_combined(si, cfg, preset, s)
        med = np.nanmedian(changes, axis=0)
        out[f"model_change_agree__{s}"] = (np.sign(changes) == np.sign(med)[None, :]).mean(axis=0)
        out[f"model_change_sd__{s}"] = np.nanstd(changes, axis=0)
        tops = np.vstack([top_mask(c, share) for c in comb])
        out[f"model_top10_share__{s}"] = tops.mean(axis=0)
        out[f"model_combined_sd__{s}"] = np.nanstd(comb, axis=0)
        out[f"model_combined_min__{s}"] = np.nanmin(comb, axis=0)
        out[f"model_combined_max__{s}"] = np.nanmax(comb, axis=0)
        # Regions: population-weighted Combined per model, then top-10 % membership.
        reg_scores = {}
        ctx = si.base[["region_code", "population", "area_km2", "land_frac"]].copy()
        for k, m in enumerate(models):
            ctx["v"] = comb[k]
            reg_scores[m] = weighted_group_mean(ctx, "region_code", ["v"])["v"]
        reg = pd.DataFrame(reg_scores)
        reg_top = pd.DataFrame(
            {m: top_mask(reg[m].to_numpy(), share) for m in models}, index=reg.index
        )
        region_rows.append(
            pd.DataFrame(
                {
                    "scenario": s,
                    "model_top10_share": reg_top.mean(axis=1),
                    "combined_model_sd": reg.std(axis=1),
                }
            )
        )
        # Weight Monte Carlo.
        hits = np.zeros(len(si.base))
        h_today_cache: dict[int, Array] = {}
        for k, wd in enumerate(draws):
            w = theme_weights(si.indicators, wd)
            h_today_cache[0] = weighted_score(si.n_today, w)
            h = weighted_score(si.n_future[s], w)
            c = combined_score(
                h, h - h_today_cache[0], cfg.blend, si.adaptive, cfg.adaptive_capacity.strength
            )
            hits += top_mask(c, share)
            if (k + 1) % 250 == 0:
                log.info("weight Monte Carlo %s: %d/%d", s, k + 1, len(draws))
        out[f"weight_top10_share__{s}"] = hits / len(draws)
        log.info("rank stability %s: %d models, %d weight draws", s, len(models), len(draws))
    out.to_parquet(UNCERTAINTY_PATH, index=False)
    names = si.base.groupby("region_code")[["region", "country"]].first()
    pd.concat(region_rows).join(names).reset_index().to_csv(
        REGION_STABILITY_PATH, index=False, float_format="%.4f"
    )
    base_cols = {i.id: si.base[f"{i.id}__base"].to_numpy() for i in si.indicators}
    corr = spearmanr(pd.DataFrame(base_cols).to_numpy(), nan_policy="omit").statistic
    pd.DataFrame(corr, index=list(base_cols), columns=list(base_cols)).to_csv(
        CORR_PATH, float_format="%.3f"
    )
    return out
