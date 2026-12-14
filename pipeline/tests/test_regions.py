"""Region aggregation (population-share weights) and its edge cases."""

from __future__ import annotations

import numpy as np
import pandas as pd
import scipy.sparse as sp

from haven.regions import Regions, _row_normalise


def _regions() -> Regions:
    # 3 cells × 2 regions: cell 0 all in A, cell 1 split 25/75, cell 2 all in B.
    share = sp.csr_matrix(np.array([[1.0, 0.0], [0.25, 0.75], [0.0, 1.0]]))
    units = pd.DataFrame({"name": ["A", "B"], "iso3": ["X", "X"], "shape_id": ["a", "b"]})
    return Regions("adm1", units, share)


def test_population_split_by_share() -> None:
    r = _regions()
    pop = np.array([100.0, 400.0, 50.0])
    np.testing.assert_allclose(r.population(pop), [200.0, 350.0])
    assert r.population(pop).sum() == pop.sum()


def test_population_weighted_mean() -> None:
    r = _regions()
    pop = np.array([100.0, 400.0, 50.0])
    v = np.array([1.0, 0.0, 3.0])
    out = r.aggregate(v, pop)
    # A: 100 people at 1, 100 at 0; B: 300 at 0, 50 at 3.
    np.testing.assert_allclose(out, [0.5, 150 / 350], rtol=1e-9)


def test_nan_cells_are_skipped() -> None:
    r = _regions()
    pop = np.array([100.0, 400.0, 50.0])
    v = np.array([np.nan, 2.0, np.nan])
    np.testing.assert_allclose(r.aggregate(v, pop), [2.0, 2.0])


def test_unpopulated_region_still_defined() -> None:
    r = _regions()
    pop = np.array([0.0, 0.0, 0.0])
    out = r.aggregate(np.array([1.0, 2.0, 3.0]), pop)
    assert np.isfinite(out).all()


def test_row_normalise() -> None:
    m = _row_normalise(sp.csr_matrix(np.array([[2.0, 2.0], [0.0, 0.0]])))
    np.testing.assert_allclose(m.toarray(), [[0.5, 0.5], [0.0, 0.0]])
