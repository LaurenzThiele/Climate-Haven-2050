"""Scoring model: transforms, pooled normalisation, weighting and blending."""

from __future__ import annotations

import numpy as np
import pytest

from haven.config import IndicatorSpec
from haven.score.model import (
    Blend,
    PooledScale,
    combined_score,
    goodness,
    load_scoring,
    percentile_rank,
    theme_weights,
    weighted_score,
)


def _ind(**kw: object) -> IndicatorSpec:
    base = dict(
        id="x",
        name="x",
        theme="heat",
        units="u",
        direction="lower_is_better",
        source="s",
        licence="l",
        citation="c",
        method="nex_ensemble",
        variable="v",
        aggregation="a",
        baseline_period="p",
    )
    base.update(kw)
    return IndicatorSpec.model_validate(base)


def test_goodness_directions_and_optimum() -> None:
    x = np.array([0.0, 10.0, 20.0])
    np.testing.assert_allclose(goodness(x, _ind()), [0.0, -10.0, -20.0])
    np.testing.assert_allclose(goodness(x, _ind(direction="higher_is_better")), x)
    np.testing.assert_allclose(goodness(x, _ind(optimum=13.0)), [-13.0, -3.0, -7.0])


def test_pooled_scale_puts_today_and_future_on_one_scale() -> None:
    today = np.array([1.0, 2.0, 3.0])
    future = today + 1.0  # everything shifts up by one unit
    scale = PooledScale.fit(np.concatenate([today, future]))
    n_today, n_future = scale.transform(today), scale.transform(future)
    assert np.all(n_future > n_today)  # the shift is visible, unlike per-period ranking
    assert n_today.min() > 0.0 and n_future.max() < 1.0


def test_pooled_scale_ties_share_mid_rank() -> None:
    scale = PooledScale.fit(np.array([0.0, 0.0, 0.0, 1.0]))
    np.testing.assert_allclose(scale.transform(np.array([0.0, 1.0])), [0.375, 0.875])
    assert np.isnan(scale.transform(np.array([np.nan]))[0])
    # Out-of-pool values are clamped to the observed range.
    assert scale.transform(np.array([5.0]))[0] == pytest.approx(0.875)


def test_theme_weights_split_within_theme() -> None:
    inds = [_ind(id="a", theme="heat"), _ind(id="b", theme="heat"), _ind(id="c", theme="water")]
    w = theme_weights(inds, {"heat": 0.5, "water": 0.5})
    np.testing.assert_allclose(w, [0.25, 0.25, 0.5])


def test_weighted_score_renormalises_over_missing() -> None:
    n = np.array([[1.0, np.nan], [0.0, 0.5]])
    out = weighted_score(n, np.array([0.5, 0.5]))
    np.testing.assert_allclose(out, [0.5, 0.5])
    assert np.isnan(weighted_score(np.full((2, 1), np.nan), np.array([0.5, 0.5]))[0])


def test_combined_score_blend_and_modifier() -> None:
    haven = np.array([0.2, 0.8])
    change = np.array([0.1, -0.1])  # first improves, second declines
    comb = combined_score(haven, change, Blend(haven=0.7, change=0.3))
    np.testing.assert_allclose(comb, [0.7 * 0.2 + 0.3 * 0.75, 0.7 * 0.8 + 0.3 * 0.25])
    mod = combined_score(
        haven, change, Blend(haven=1, change=0), np.array([1.0, 0.0]), strength=1.0
    )
    np.testing.assert_allclose(mod, [0.2, 0.0])


def test_percentile_rank() -> None:
    np.testing.assert_allclose(percentile_rank(np.array([3.0, 1.0, 2.0])), [5 / 6, 1 / 6, 0.5])


def test_presets_cover_scored_themes() -> None:
    from haven.config import load_indicators

    cfg = load_scoring()
    themes = {i.theme for i in load_indicators().scored}
    assert cfg.default_preset in cfg.presets
    for name, p in cfg.presets.items():
        assert themes <= set(p.weights), f"preset {name} misses themes {themes - set(p.weights)}"
        assert sum(p.weights.values()) == pytest.approx(1.0, abs=1e-6)
