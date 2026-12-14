"""Generated documentation helpers."""

from __future__ import annotations

import numpy as np

from haven.report.findings import _pct, _wmean, _wquantile, _wshare


def test_weighted_stats() -> None:
    v = np.array([1.0, 2.0, 3.0, np.nan])
    w = np.array([1.0, 1.0, 2.0, 5.0])
    assert _wmean(v, w) == 2.25
    assert _wquantile(v, w, 0.5) == 2.0
    assert _wshare(v > 1.5, w, np.isfinite(v)) == 0.75


def test_pct_wording() -> None:
    assert _pct(0.0) == "0 %"
    assert _pct(0.003) == "less than 1 %"
    assert _pct(0.456) == "46 %"
