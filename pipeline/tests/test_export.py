"""Quantisation round-trips and binary layout."""

from __future__ import annotations

import numpy as np

from haven.export.web import BinWriter, dequantise, offset_codes, quantise, ref_code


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


def _decode(bw: BinWriter, name: str) -> np.ndarray:
    """Python mirror of the browser's Bin.raw for shuffle/delta fields."""
    f = bw.fields[name]
    buf = b"".join(bw.parts)
    dt = {"u16": "<u2", "u32": "<u4", "i32": "<i4", "f32": "<f4", "u8": "u1"}[f["dtype"]]
    size = np.dtype(dt).itemsize
    raw = np.frombuffer(buf, np.uint8, f["length"] * size, f["offset"])
    if "shuffle" in f.get("enc", []):
        raw = raw.reshape(size, -1).T.copy()
    out = np.frombuffer(raw.tobytes(), dt)
    if "delta" in f.get("enc", []):
        out = np.cumsum(out, dtype=out.dtype)
    return out


def test_binwriter_shuffle_and_delta_round_trip() -> None:
    rng = np.random.default_rng(0)
    cells = np.sort(rng.integers(0, 2**32 - 1, 500, dtype=np.uint64)).astype(np.uint32)
    cells = np.concatenate([cells, cells[:10]])  # non-monotone: deltas wrap
    pop = rng.random(77).astype(np.float32)
    bw = BinWriter()
    bw.add("u8", np.arange(5, dtype=np.uint8))
    bw.add("cells", cells, delta=True)
    bw.add("pop", pop)
    assert bw.fields["cells"]["enc"] == ["delta", "shuffle"]
    assert "enc" not in bw.fields["u8"]
    np.testing.assert_array_equal(_decode(bw, "cells"), cells)
    np.testing.assert_array_equal(_decode(bw, "pop"), pop)
    np.testing.assert_array_equal(_decode(bw, "u8"), np.arange(5))


def test_offset_codes_lossless() -> None:
    v = np.array([0.0, 10.0, 50.0, 99.0, 100.0, np.nan])
    value = quantise(v, 0.0, 100.0, 16)
    for bound, sign in ((v - 3.0, -1), (v + 7.0, 1)):
        codes = quantise(bound, 0.0, 100.0, 8)
        stored = offset_codes(codes, value, sign)
        assert stored is not None
        r = ref_code(value)
        back = (r + sign * stored.astype(np.int64)) % 256
        back[value == 65535] = 255
        np.testing.assert_array_equal(back, codes)
    # a bound missing where the value is not cannot be stored as an offset
    codes = quantise(np.array([1.0, np.nan]), 0.0, 100.0, 8)
    assert offset_codes(codes, quantise(np.array([1.0, 2.0]), 0.0, 100.0, 16), 1) is None
