"""The delta method and ensemble statistics.

For every model *m*, cell *c* and indicator:

    Δ_m(c)   = F_m(c) − H_m(c)          (model future minus the SAME model's historical run)
    B(c)     = median_m H_m(c)          (baseline: bias-adjusted historical ensemble median)
    A_m(c)   = clip(B(c) + Δ_m(c))      (per-model absolute 2050 value)
    A(c)     = clip(B(c) + median_m Δ_m(c))   central 2050 estimate
    p10/p90  = B(c) + 10th/90th percentile of Δ_m(c)
    agree(c) = share of models whose Δ_m has the same sign as the median Δ

A model's future is never compared with another model's (or the observations') historical
climate, so each model's systematic biases cancel in its own delta. Because NEX-GDDP-CMIP6 is
bias-adjusted towards observations, B is a close proxy for the observed 1995–2014 climatology.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]


@dataclass(frozen=True)
class EnsembleResult:
    """Ensemble statistics for one indicator and one scenario (arrays over cells)."""

    baseline: Array
    future_p50: Array
    future_p10: Array
    future_p90: Array
    delta_p50: Array
    delta_p10: Array
    delta_p90: Array
    agreement: Array
    per_model_future: Array  # (n_models, n_cells)


def model_deltas(historical: Array, future: Array) -> Array:
    """Per-model deltas. Inputs are ``(n_models, n_cells)`` with matching model order."""
    hist = np.asarray(historical, dtype=np.float64)
    fut = np.asarray(future, dtype=np.float64)
    if hist.shape != fut.shape:
        raise ValueError(
            f"historical {hist.shape} and future {fut.shape} must align model-by-model"
        )
    return fut - hist


def sign_agreement(deltas: Array, tolerance: float = 0.0) -> Array:
    """Share of models agreeing with the sign of the ensemble-median delta.

    Changes with ``|Δ| <= tolerance`` count as zero, so "no change" in every model (e.g. frost days
    in the tropics) gives full agreement rather than noise.
    """
    med = np.nanmedian(deltas, axis=0)

    def _sign(x: Array) -> Array:
        return np.where(np.abs(x) <= tolerance, 0.0, np.sign(x))

    same = _sign(deltas) == _sign(med)[None, :]
    valid = np.isfinite(deltas)
    with np.errstate(invalid="ignore"):
        out = (same & valid).sum(axis=0) / valid.sum(axis=0)
    out = np.asarray(out, dtype=np.float64)
    out[valid.sum(axis=0) == 0] = np.nan
    return out


def ensemble_stats(
    historical: Array,
    future: Array,
    *,
    lower: float | None = None,
    upper: float | None = None,
    tolerance: float = 0.0,
) -> EnsembleResult:
    """Apply the delta method to aligned ``(n_models, n_cells)`` arrays.

    Args:
        historical: Each model's historical climatology.
        future: Each model's future climatology (same model order).
        lower, upper: Physical bounds applied to absolute values (e.g. 0 and 366 days).
        tolerance: Deltas within ±tolerance are treated as no change for sign agreement.
    """
    deltas = model_deltas(historical, future)
    with np.errstate(all="ignore"):
        baseline = np.nanmedian(historical, axis=0)
        d10, d50, d90 = np.nanpercentile(deltas, [10, 50, 90], axis=0)

    def _clip(x: Array) -> Array:
        lo = -np.inf if lower is None else lower
        hi = np.inf if upper is None else upper
        return np.asarray(np.clip(x, lo, hi), dtype=np.float64)

    return EnsembleResult(
        baseline=_clip(baseline),
        future_p50=_clip(baseline + d50),
        future_p10=_clip(baseline + d10),
        future_p90=_clip(baseline + d90),
        delta_p50=np.asarray(d50, dtype=np.float64),
        delta_p10=np.asarray(d10, dtype=np.float64),
        delta_p90=np.asarray(d90, dtype=np.float64),
        agreement=sign_agreement(deltas, tolerance),
        per_model_future=_clip(baseline[None, :] + deltas),
    )
