"""Data-upgrade helpers: ISIMIP time axes, SSP population growth, ND-GAIN, Dirichlet, CDS."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from haven.indicators.isimip import _years
from haven.indicators.ndgain import latest_readiness
from haven.indicators.ssp_population import MIN_POP_2020, growth_factors
from haven.score.model import load_scoring
from haven.sources.cds import request_hash
from haven.validate.uncertainty import dirichlet_weights


def test_isimip_time_axes() -> None:
    gs = _years(np.array([249.0, 413.0]), "growing seasons since 1601-01-01 00:00:00", "360_day")
    np.testing.assert_array_equal(gs, [1850, 2014])
    days = _years(np.array([0.0, 365.0 * 2]), "days since 2015-1-1 00:00:00", "noleap")
    np.testing.assert_array_equal(days, [2015, 2017])


def test_growth_factors_fall_back_to_country_where_sparse() -> None:
    p20 = np.array([10_000.0, 1.0, 5_000.0, np.nan])
    p50 = np.array([20_000.0, 100.0, 5_000.0, np.nan])
    country = np.array(["A", "A", "B", "C"], dtype=object)
    g = growth_factors(p20, p50, country)
    assert g[0] == pytest.approx(2.0)
    assert MIN_POP_2020 > 1.0  # the second cell is too sparse for its own ratio
    assert g[1] == pytest.approx(20_100.0 / 10_001.0)  # national growth of A
    assert g[2] == pytest.approx(1.0)
    world = (20_000 + 100 + 5_000) / (10_000 + 1 + 5_000)
    assert g[3] == pytest.approx(world)  # country without SSP data: world growth


def test_latest_readiness_takes_last_available_year() -> None:
    t = pd.DataFrame(
        {
            "ISO3": ["AAA", "BBB", "CCC"],
            "Name": ["a", "b", "c"],
            "2020": [0.4, 0.5, np.nan],
            "2021": [0.45, np.nan, np.nan],
        }
    )
    r = latest_readiness(t)
    assert r["AAA"] == pytest.approx(0.45) and r["BBB"] == pytest.approx(0.5)
    assert "CCC" not in r.index


def test_dirichlet_keeps_switched_off_themes_at_zero() -> None:
    cfg = load_scoring()
    themes = sorted(cfg.presets[cfg.default_preset].weights)
    draws = dirichlet_weights(cfg, themes, np.random.default_rng(1))
    assert all(d["pressure"] == 0.0 for d in draws)
    assert all(abs(sum(d.values()) - 1.0) < 1e-9 for d in draws)


def test_cds_request_hash_is_order_independent() -> None:
    a = request_hash("x", {"variable": ["t"], "year": "2000"})
    b = request_hash("x", {"year": "2000", "variable": ["t"]})
    assert a == b and len(a) == 16
