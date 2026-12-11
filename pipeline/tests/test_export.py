"""Quantisation round-trips and binary layout."""

from __future__ import annotations

import numpy as np

from haven.export.web import BinWriter, dequantise, quantise


def test_quantise_round_trip_16bit() -> None:
    v = np.array([0.0, 12.3, 365.0, np.nan])
    q = quantise(v, 0.0, 366.0, 16)
    back = dequantise(q, 0.0, 366.0, 16)
    np.testing.assert_allclose(back[:3], v[:3], atol=366 / 65534)
    assert q[3] == 65535 and np.isnan(back[3])


def test_quantise_8bit_clips() -> None:
    q = quantise(np.array([-1.0, 0.5, 2.0]), 0.0, 1.0, 8)
    assert q.tolist() == [0, 127, 254]


def test_binwriter_alignment() -> None:
    bw = BinWriter()
    bw.add("a", np.array([1, 2, 3], dtype=np.uint8))
    bw.add("b", np.array([1.5], dtype=np.float32))
    assert bw.fields["b"]["offset"] % 4 == 0
    assert bw.fields["a"]["length"] == 3 and bw.fields["b"]["dtype"] == "f32"
