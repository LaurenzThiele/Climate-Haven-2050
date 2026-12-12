"""The delta method: each model is compared only with its own historical run."""

from __future__ import annotations

import numpy as np
import pytest

from haven.ensemble.delta import ensemble_stats, model_deltas, sign_agreement


def test_delta_uses_each_models_own_historical_run() -> None:
    # Three models with very different biases (+10, 0, -10) but the same warming (+2).
    truth_hist = np.array([[20.0, 5.0]])
    bias = np.array([[10.0], [0.0], [-10.0]])
    hist = truth_hist + bias
    fut = hist + 2.0
    res = ensemble_stats(hist, fut)
    np.testing.assert_allclose(res.delta_p50, 2.0)
    np.testing.assert_allclose(res.delta_p10, 2.0)
    np.testing.assert_allclose(res.delta_p90, 2.0)  # biases cancel: no spurious spread
    np.testing.assert_allclose(res.future_p50, res.baseline + 2.0)


def test_shuffled_model_order_would_change_the_result() -> None:
    # Guard against cross-model comparisons: pairing future of model A with historical of model B
    # introduces the bias difference into the delta.
    hist = np.array([[30.0], [10.0]])
    fut = hist + 1.0
    np.testing.assert_allclose(model_deltas(hist, fut), [[1.0], [1.0]])
    np.testing.assert_allclose(model_deltas(hist, fut[::-1]), [[-19.0], [21.0]])


def test_misaligned_shapes_raise() -> None:
    with pytest.raises(ValueError):
        model_deltas(np.zeros((3, 4)), np.zeros((2, 4)))


def test_percentiles_bounds_and_agreement() -> None:
    hist = np.zeros((5, 1))
    fut = np.array([[-1.0], [1.0], [2.0], [3.0], [4.0]])
    res = ensemble_stats(hist, fut, lower=0.0)
    assert res.delta_p50[0] == pytest.approx(2.0)
    assert res.delta_p10[0] < res.delta_p50[0] < res.delta_p90[0]
    assert res.agreement[0] == pytest.approx(0.8)  # 4 of 5 models warm
    assert res.per_model_future.min() == 0.0  # clipped at the physical lower bound
    assert res.per_model_future.shape == (5, 1)


def test_no_change_everywhere_is_full_agreement() -> None:
    d = np.zeros((8, 3))
    np.testing.assert_allclose(sign_agreement(d), 1.0)


def test_nan_models_are_ignored() -> None:
    hist = np.array([[0.0], [0.0], [np.nan]])
    fut = np.array([[1.0], [3.0], [np.nan]])
    res = ensemble_stats(hist, fut)
    assert res.delta_p50[0] == pytest.approx(2.0)
    assert res.agreement[0] == pytest.approx(1.0)
