"""Download cache: checksum verification and lockfile behaviour (no network needed)."""

from __future__ import annotations

from pathlib import Path

import pytest

from haven.sources import http


def test_file_digest(tmp_path: Path) -> None:
    p = tmp_path / "a.txt"
    p.write_bytes(b"abc")
    assert http.file_digest(p, "md5") == "900150983cd24fb0d6963f7d28e17f72"


def test_cached_file_with_matching_md5_skips_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = tmp_path / "a.txt"
    p.write_bytes(b"abc")

    def _boom(*_a: object, **_k: object) -> None:
        raise AssertionError("network must not be used")

    monkeypatch.setattr(http.requests, "get", _boom)
    assert (
        http.fetch("https://example.invalid/a.txt", p, md5="900150983cd24fb0d6963f7d28e17f72") == p
    )


def test_lockfile_detects_changed_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http, "LOCKFILE", tmp_path / "lock.json")
    p = tmp_path / "b.bin"
    p.write_bytes(b"first")
    assert http._verify("u", p, None, True, raise_on_fail=True)  # trust on first use
    p.write_bytes(b"second")
    with pytest.raises(http.ChecksumError):
        http._verify("u", p, None, True, raise_on_fail=True)
