"""Annual climate indices from daily data.

All functions take arrays shaped ``(time, points)`` for one calendar year and return one value per
point. They are pure NumPy so they can be unit-tested with synthetic series. Definitions follow the
ETCCDI conventions (Zhang et al. 2011) where an ETCCDI index exists:

* ``TX35``: days with Tmax > 35 °C (CCKP "hot days" definition, thresholded at 35 °C).
* ``TR``: tropical nights, Tmin > 20 °C.
* ``FD``: frost days, Tmin < 0 °C.
* ``CDD``: maximum length of a dry spell, consecutive days with precipitation < 1 mm.
* ``Rx5day``: maximum consecutive 5-day precipitation total.

Missing values (NaN) are propagated: a point with any NaN in the year returns NaN.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float32] | NDArray[np.float64]

KELVIN = 273.15
SECONDS_PER_DAY = 86400.0


def _nan_if_missing(result: NDArray[Any], data: NDArray[Any]) -> NDArray[np.float64]:
    missing = np.isnan(data).any(axis=0)
    out = np.asarray(result, dtype=np.float64).copy()
    out[missing] = np.nan
    return out


def count_above(x: FloatArray, threshold: float) -> NDArray[np.float64]:
    """Number of days with ``x > threshold``."""
    return _nan_if_missing((x > threshold).sum(axis=0), x)


def count_below(x: FloatArray, threshold: float) -> NDArray[np.float64]:
    """Number of days with ``x < threshold``."""
    return _nan_if_missing((x < threshold).sum(axis=0), x)


def max_spell_length(condition: NDArray[np.bool_]) -> NDArray[np.float64]:
    """Longest run of consecutive ``True`` values along the time axis."""
    run = np.zeros(condition.shape[1:], dtype=np.int32)
    best = np.zeros_like(run)
    for day in condition:
        run = np.where(day, run + 1, 0)
        np.maximum(best, run, out=best)
    return best.astype(np.float64)


def consecutive_dry_days(pr_mm: FloatArray, wet_threshold: float = 1.0) -> NDArray[np.float64]:
    """ETCCDI CDD: maximum number of consecutive days with precipitation < 1 mm."""
    return _nan_if_missing(max_spell_length(pr_mm < wet_threshold), pr_mm)


def max_n_day_total(pr_mm: FloatArray, n: int = 5) -> NDArray[np.float64]:
    """ETCCDI RxNday: maximum precipitation total over ``n`` consecutive days (within the year)."""
    if pr_mm.shape[0] < n:
        raise ValueError("series shorter than window")
    csum = np.cumsum(np.nan_to_num(pr_mm, nan=0.0), axis=0, dtype=np.float64)
    csum = np.concatenate([np.zeros((1, *pr_mm.shape[1:])), csum], axis=0)
    window = csum[n:] - csum[:-n]
    return _nan_if_missing(window.max(axis=0), pr_mm)


def wet_bulb_stull(t_c: FloatArray, rh_pct: FloatArray) -> NDArray[np.float64]:
    """Wet-bulb temperature (°C) from air temperature and relative humidity (Stull 2011).

    Empirical fit valid for RH 5–99 % and T −20–50 °C at standard sea-level pressure; accuracy is
    about ±1 °C in that range. RH is clipped to the validity range.
    """
    t = np.asarray(t_c, dtype=np.float64)
    rh = np.clip(np.asarray(rh_pct, dtype=np.float64), 5.0, 99.0)
    return (
        t * np.arctan(0.151977 * np.sqrt(rh + 8.313659))
        + np.arctan(t + rh)
        - np.arctan(rh - 1.676331)
        + 0.00391838 * rh**1.5 * np.arctan(0.023101 * rh)
        - 4.686035
    )


def saturation_vapour_pressure(t_c: FloatArray) -> NDArray[np.float64]:
    """Saturation vapour pressure over water (hPa), Bolton (1980)."""
    t = np.asarray(t_c, dtype=np.float64)
    return 6.112 * np.exp(17.67 * t / (t + 243.5))


def rh_at_tmax(
    tmax_c: FloatArray, tmean_c: FloatArray, rh_mean_pct: FloatArray
) -> NDArray[np.float64]:
    """Estimate relative humidity at the time of Tmax from daily-mean RH.

    Assumes the actual vapour pressure is roughly constant through the day (a standard
    approximation, e.g. FAO-56 practice), so ``e = RH_mean * es(T_mean)`` and
    ``RH_tmax = e / es(T_max)``. Without this step, combining Tmax with daily-mean RH overstates
    peak wet-bulb temperature by 2–4 °C in the humid tropics.
    """
    e = np.asarray(rh_mean_pct, dtype=np.float64) / 100.0 * saturation_vapour_pressure(tmean_c)
    return np.clip(100.0 * e / saturation_vapour_pressure(tmax_c), 0.0, 100.0)


def monthly_reduce(
    x: FloatArray, months: NDArray[np.integer], how: str = "mean"
) -> NDArray[np.float64]:
    """Reduce daily values to 12 monthly values (``mean`` or ``sum``); returns ``(12, points)``."""
    out = np.full((12, *x.shape[1:]), np.nan)
    for m in range(1, 13):
        sel = months == m
        if not sel.any():
            continue
        block = x[sel]
        out[m - 1] = block.mean(axis=0) if how == "mean" else block.sum(axis=0)
    return out


def annual_indices(
    tasmax_k: FloatArray,
    tasmin_k: FloatArray,
    pr_flux: FloatArray,
    hurs: FloatArray,
    months: NDArray[np.integer],
) -> dict[str, NDArray[np.float64]]:
    """Compute every annual index used by the pipeline for one model-year.

    Args:
        tasmax_k: Daily maximum near-surface air temperature (K), ``(time, points)``.
        tasmin_k: Daily minimum temperature (K).
        pr_flux: Precipitation flux (kg m-2 s-1).
        hurs: Daily-mean near-surface relative humidity (%).
        months: Calendar month (1–12) of each day.

    Returns:
        Mapping of index name to values per point. Monthly fields have shape ``(12, points)``.
    """
    tx = tasmax_k - KELVIN
    tn = tasmin_k - KELVIN
    pr = pr_flux * SECONDS_PER_DAY
    tmean = 0.5 * (tx + tn)
    # Approximate daily-peak wet-bulb: Tmax combined with RH adjusted to the time of Tmax.
    tw = wet_bulb_stull(tx, rh_at_tmax(tx, tmean, hurs))
    monthly_t = monthly_reduce(tmean, months, "mean")
    out: dict[str, NDArray[np.float64]] = {
        "tx_gt35": count_above(tx, 35.0),
        "tx_gt40": count_above(tx, 40.0),
        "tn_gt20": count_above(tn, 20.0),
        "tn_lt0": count_below(tn, 0.0),
        "tw_ge26": count_above(tw, 26.0 - 1e-9),
        "tw_ge28": count_above(tw, 28.0 - 1e-9),
        "tw_ge30": count_above(tw, 30.0 - 1e-9),
        "tw_max": _nan_if_missing(tw.max(axis=0), tw),
        "hotdry": _nan_if_missing(((tx >= 30.0) & (hurs <= 30.0)).sum(axis=0), tx + hurs),
        "tmean": _nan_if_missing(tmean.mean(axis=0), tmean),
        "tx_mean": _nan_if_missing(tx.mean(axis=0), tx),
        "tn_mean": _nan_if_missing(tn.mean(axis=0), tn),
        "seasonal_range": monthly_t.max(axis=0) - monthly_t.min(axis=0),
        "prcptot": _nan_if_missing(pr.sum(axis=0), pr),
        "cdd": consecutive_dry_days(pr),
        "rx5day": max_n_day_total(pr, 5),
        "hurs_mean": _nan_if_missing(np.asarray(hurs, dtype=np.float64).mean(axis=0), hurs),
    }
    monthly_p = monthly_reduce(pr, months, "sum")
    for m in range(12):
        out[f"tmean_m{m + 1:02d}"] = monthly_t[m]
        out[f"pr_m{m + 1:02d}"] = monthly_p[m]
    return out
