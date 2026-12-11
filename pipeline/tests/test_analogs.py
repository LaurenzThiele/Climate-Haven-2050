"""Climate analogue matching on synthetic climates."""

from __future__ import annotations

import numpy as np
import pytest

from haven.analogs.match import climate_features, great_circle_km, match_analogs


def test_features() -> None:
    t = np.tile(np.arange(12, dtype=float), (1, 1))
    p = np.full((1, 12), 10.0)
    f = climate_features(t, p)[0]
    assert f[0] == pytest.approx(5.5) and f[1] == 11 and f[2] == 0
    assert f[3] == pytest.approx(np.log1p(120.0)) and f[4] == pytest.approx(0.0)


def test_warming_shifts_analog_to_warmer_present_cell() -> None:
    # Present climates along a temperature gradient; warming by one step should map each cell to
    # its warmer neighbour, and the warmest cell's future has no analogue.
    temps = np.arange(0.0, 30.0, 1.0)
    present = np.column_stack(
        [temps, temps + 10, temps - 10, np.full_like(temps, 6.0), np.full_like(temps, 0.5)]
    )
    future = present.copy()
    future[:, :3] += 1.0
    r = match_analogs(present, future, np.ones(len(temps), dtype=bool))
    np.testing.assert_array_equal(r.index[:-1], np.arange(1, len(temps)))
    assert r.distance[:-1].max() == pytest.approx(0.0)
    future[-1, :3] += 10.0  # far outside today's climate space
    r2 = match_analogs(present, future, np.ones(len(temps), dtype=bool))
    assert r2.novel[-1] and not r2.novel[:-1].any()


def test_candidates_restrict_matches() -> None:
    present = np.array([[0.0] * 5, [1.0] * 5, [2.0] * 5])
    cand = np.array([True, False, True])
    r = match_analogs(present, present, cand)
    assert r.index[1] in (0, 2)


def test_great_circle() -> None:
    assert great_circle_km(np.array([0.0]), np.array([0.0]), np.array([0.0]), np.array([1.0]))[
        0
    ] == pytest.approx(111.2, abs=0.2)


def test_separation_aware_novelty_reference() -> None:
    # Pairs of near-identical climates 100 km apart; distinct climates between pairs, far apart.
    # The plain nearest-neighbour reference is ~0 (the twin), so any change looks novel; the
    # separation-aware reference compares against climates at least 500 km away instead.
    rng = np.random.default_rng(0)
    centres = rng.normal(size=(40, 5)) * 3
    present = np.repeat(centres, 2, axis=0)
    present[1::2] += 1e-3
    lat = np.repeat(np.arange(40) * 10.0 - 60, 2)
    lat[1::2] += 0.9  # ~100 km north of its twin
    lon = np.zeros_like(lat)
    future = present + 0.5
    cand = np.ones(len(present), dtype=bool)
    plain = match_analogs(present, future, cand)
    aware = match_analogs(present, future, cand, coords=(lat, lon))
    assert plain.threshold < 0.01
    assert aware.threshold > 1.0
    assert plain.novel.mean() > 0.9
    assert aware.novel.mean() < 0.1


def test_novelty_pool_counts_unpopulated_climates() -> None:
    # A cold climate exists today only in an unpopulated cell. Warming moves a colder cell into
    # it: the populated analogue is far, but the climate is not novel because it exists on land.
    present = np.array([[float(t)] * 3 + [6.0, 0.5] for t in (-30, -12, 0, 10, 20)])
    future = present.copy()
    future[0, :3] = -12.0  # coldest cell warms into the (unpopulated) -12 climate
    cand = np.array([False, False, True, True, True])
    pop_only = match_analogs(present, future, cand)
    pooled = match_analogs(present, future, cand, novelty_pool=np.ones(5, dtype=bool))
    assert pop_only.novel[0]
    assert not pooled.novel[0]
    assert pooled.index[0] == pop_only.index[0] == 2
