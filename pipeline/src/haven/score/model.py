"""The scoring model.

**Goodness transform.** Each indicator is turned into "higher is better": ``−x`` for
lower-is-better indicators, ``x`` for higher-is-better, and ``−|x − optimum|`` for indicators with
an optimum (mean temperature).

**Pooled percentile normalisation.** For each indicator the goodness values of the baseline and
of the central 2050 estimate under *both* scenarios are pooled (3 × n cells) and each value is
replaced by its mid-rank percentile in that pool (ties share the average rank, so all cells with
zero hot days get the same score). Today and 2050 are therefore on one common 0–1 scale and
directly comparable. Values that are not in the pool (per-model or sampled futures) are mapped by
interpolating the pooled empirical CDF.

**Scores** (all on 0–1 unless stated):

* Haven(state) = Σ_themes w_t · mean_{i∈t} N_i(state), weights renormalised over available values.
* Change(s)    = Haven(2050, s) − Haven(today), in −1…1 (positive = improving).
* Combined(s)  = blend_h · Haven(2050, s) + blend_c · rank(Change(s)), where rank is the
  percentile of a cell's change among all cells, then optionally modulated by adaptive capacity.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np
import yaml
from numpy.typing import NDArray
from pydantic import BaseModel
from scipy.stats import rankdata

from haven.config import IndicatorSpec
from haven.paths import CONFIG_DIR

Array = NDArray[np.float64]


class Preset(BaseModel):
    """A named set of theme weights."""

    label: str
    description: str
    weights: dict[str, float]


class Blend(BaseModel):
    """Weights of Haven and Change in the combined score."""

    haven: float
    change: float


class AdaptiveCapacity(BaseModel):
    """Optional adaptive-capacity modifier."""

    strength: float = 0.0
    source: Literal["gdp_per_capita", "ndgain_readiness"] = "gdp_per_capita"


class RankingConfig(BaseModel):
    """Ranking parameters."""

    top_n: int
    min_population: float
    min_country_population: float
    top_share: float


class UncertaintyConfig(BaseModel):
    """Monte Carlo parameters for weight sensitivity."""

    dirichlet_concentration: float
    n_weight_samples: int
    seed: int


class ScoringConfig(BaseModel):
    """``config/scoring.yaml``."""

    blend: Blend
    adaptive_capacity: AdaptiveCapacity
    default_preset: str
    presets: dict[str, Preset]
    rankings: RankingConfig
    uncertainty: UncertaintyConfig


@lru_cache(maxsize=2)
def load_scoring(path: Path = CONFIG_DIR / "scoring.yaml") -> ScoringConfig:
    """Load and validate the scoring configuration."""
    return ScoringConfig.model_validate(yaml.safe_load(path.read_text()))


def goodness(values: NDArray[np.floating], ind: IndicatorSpec) -> Array:
    """Transform raw values so that higher is always better."""
    x = np.asarray(values, dtype=np.float64)
    if ind.optimum is not None:
        return -np.abs(x - ind.optimum)
    return x if ind.direction == "higher_is_better" else -x


@dataclass(frozen=True)
class PooledScale:
    """Empirical CDF of pooled goodness values for one indicator."""

    sorted_values: Array
    sorted_pct: Array

    @classmethod
    def fit(cls, pooled: NDArray[np.floating]) -> PooledScale:
        """Fit on pooled values (NaNs ignored); percentiles are mid-ranks scaled to 0–1."""
        v = np.asarray(pooled, dtype=np.float64)
        v = v[np.isfinite(v)]
        if v.size == 0:
            raise ValueError("cannot fit a scale on an empty pool")
        ranks = rankdata(v, method="average")
        pct = (ranks - 0.5) / v.size
        order = np.argsort(v, kind="mergesort")
        uniq, idx = np.unique(v[order], return_index=True)
        return cls(sorted_values=uniq, sorted_pct=pct[order][idx])

    def transform(self, values: NDArray[np.floating]) -> Array:
        """Map values to pooled percentiles (linear interpolation, clamped at the ends)."""
        x = np.asarray(values, dtype=np.float64)
        out = np.interp(x, self.sorted_values, self.sorted_pct)
        out[~np.isfinite(x)] = np.nan
        return np.asarray(out)


def theme_weights(indicators: list[IndicatorSpec], weights: dict[str, float]) -> Array:
    """Per-indicator weights: each theme's weight split equally among its indicators."""
    themes = [i.theme for i in indicators]
    counts = {t: themes.count(t) for t in set(themes)}
    w = np.array([weights.get(t, 0.0) / counts[t] for t in themes], dtype=np.float64)
    if w.sum() <= 0:
        raise ValueError("weights sum to zero")
    return w / w.sum()


def weighted_score(normalised: Array, weights: Array) -> Array:
    """Weighted mean over indicators (rows of ``normalised``: (n_ind, n_cells)), NaN-aware."""
    valid = np.isfinite(normalised)
    w = np.where(valid, weights[:, None], 0.0)
    num = np.nansum(np.where(valid, normalised, 0.0) * w, axis=0)
    den = w.sum(axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = num / den
    out[den <= 0] = np.nan
    return np.asarray(out)


def percentile_rank(values: Array) -> Array:
    """Mid-rank percentile of each finite value among all finite values (0–1)."""
    out = np.full(values.shape, np.nan)
    ok = np.isfinite(values)
    if ok.any():
        out[ok] = (rankdata(values[ok], method="average") - 0.5) / ok.sum()
    return out


def combined_score(
    haven_future: Array,
    change: Array,
    blend: Blend,
    adaptive: Array | None = None,
    strength: float = 0.0,
) -> Array:
    """Blend of the 2050 Haven score and the percentile rank of the Change score."""
    total = blend.haven + blend.change
    comb = (blend.haven * haven_future + blend.change * percentile_rank(change)) / total
    if adaptive is not None and strength > 0:
        ac = np.where(np.isfinite(adaptive), adaptive, 0.5)
        comb = comb * (1.0 - strength + strength * ac)
    return np.asarray(comb)
