"""Unit tests for the daily climate-index functions, using hand-checkable synthetic series."""

from __future__ import annotations

import numpy as np
import pytest

from haven.indicators import daily_indices as di


def test_count_above_and_below() -> None:
    x = np.array([[34.0, 36.0], [35.0, 35.1], [36.0, -1.0]])
    np.testing.assert_array_equal(di.count_above(x, 35.0), [1, 2])  # strict inequality
    np.testing.assert_array_equal(di.count_below(x, 0.0), [0, 1])


def test_nan_propagates() -> None:
    x = np.array([[40.0, 40.0], [np.nan, 40.0]])
    out = di.count_above(x, 35.0)
    assert np.isnan(out[0]) and out[1] == 2


def test_consecutive_dry_days() -> None:
    pr = np.array([0, 0, 5, 0, 0, 0, 2, 0], dtype=float)[:, None]
    assert di.consecutive_dry_days(pr)[0] == 3
    assert di.consecutive_dry_days(np.zeros((10, 1)))[0] == 10
    assert di.consecutive_dry_days(np.full((10, 1), 3.0))[0] == 0


def test_rx5day() -> None:
    pr = np.zeros((20, 1))
    pr[3:8, 0] = 10.0  # 50 mm over exactly five days
    pr[15, 0] = 45.0
    assert di.max_n_day_total(pr, 5)[0] == pytest.approx(50.0)


def test_rx5day_rejects_short_series() -> None:
    with pytest.raises(ValueError):
        di.max_n_day_total(np.zeros((3, 1)), 5)


def test_wet_bulb_stull_reference_value() -> None:
    # Stull (2011): T = 20 °C, RH = 50 % gives Tw = 13.7 °C.
    assert di.wet_bulb_stull(np.array(20.0), np.array(50.0)) == pytest.approx(13.7, abs=0.1)
    # Saturated air: wet-bulb ~ dry-bulb.
    assert di.wet_bulb_stull(np.array(30.0), np.array(99.0)) == pytest.approx(30.0, abs=0.5)


def test_rh_at_tmax_is_lower_than_mean_rh() -> None:
    rh = di.rh_at_tmax(np.array(32.0), np.array(28.0), np.array(80.0))
    assert 55.0 < float(rh) < 80.0
    # If Tmax equals Tmean, RH is unchanged.
    assert float(di.rh_at_tmax(np.array(25.0), np.array(25.0), np.array(60.0))) == pytest.approx(
        60.0
    )


def test_monthly_reduce_and_seasonal_range() -> None:
    months = np.repeat(np.arange(1, 13), 30)
    x = np.repeat(np.arange(12, dtype=float), 30)[:, None]
    mean = di.monthly_reduce(x, months, "mean")
    np.testing.assert_allclose(mean[:, 0], np.arange(12))
    total = di.monthly_reduce(np.ones((360, 1)), months, "sum")
    np.testing.assert_allclose(total[:, 0], 30.0)


def test_annual_indices_units_and_keys() -> None:
    n = 365
    months = np.concatenate(
        [np.full(d, m) for m, d in enumerate([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31], 1)]
    )
    tx = np.full((n, 2), 273.15 + 36.0)
    tx[:, 1] = 273.15 + 10.0
    tn = tx - 10.0
    pr = np.full((n, 2), 2.0 / 86400.0)  # 2 mm/day
    hurs = np.full((n, 2), 50.0)
    out = di.annual_indices(tx, tn, pr, hurs, months)
    assert out["tx_gt35"][0] == n and out["tx_gt35"][1] == 0
    assert out["tn_gt20"][0] == n  # Tmin 26 °C
    assert out["tn_lt0"][1] == 0  # Tmin 0 °C is not < 0
    assert out["prcptot"][0] == pytest.approx(730.0)
    assert out["rx5day"][0] == pytest.approx(10.0)
    assert out["cdd"][0] == 0
    assert out["tmean"][0] == pytest.approx(31.0)
    assert out["seasonal_range"][0] == pytest.approx(0.0)
    assert "tmean_m07" in out and "pr_m12" in out
