"""Generated documentation helpers."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from haven.config import load_indicators
from haven.report.findings import _pct, _wmean, _wquantile, _wshare
from haven.report.sources_doc import write_sources_doc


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


def test_sources_doc_lists_every_indicator(tmp_path: Path) -> None:
    path = write_sources_doc(tmp_path / "data-sources.md")
    text = path.read_text()
    for ind in load_indicators().indicators:
        assert ind.name in text
    assert "CC BY-NC-SA" in text  # GAEZ licence carried through


def test_table_cell_escapes_pipes() -> None:
    from haven.report.sources_doc import _cell

    assert _cell("a | b\n c") == "a \\| b c"
