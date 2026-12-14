"""Read single members of very large remote ZIP archives with HTTP range requests.

The IPCC AR6 sea-level projections are distributed as ~9 GB ZIP files on Zenodo; we need a few
hundred MB of them. :class:`RangeFile` is a read-only, seekable file object backed by HTTP
``Range`` requests with a small block cache, which is all :mod:`zipfile` needs to list an archive
and stream one member out of it.
"""

from __future__ import annotations

import io
import logging
import shutil
import time
import zipfile
from pathlib import Path

import requests

log = logging.getLogger(__name__)

BLOCK = 8 * 1024 * 1024


class RangeFile(io.RawIOBase):
    """Seekable read-only view of a remote file that supports HTTP range requests."""

    def __init__(self, url: str, *, block: int = BLOCK, retries: int = 5) -> None:
        self.url = url
        self.block = block
        self.retries = retries
        self.session = requests.Session()
        head = self.session.head(url, allow_redirects=True, timeout=60)
        head.raise_for_status()
        self.url = head.url  # follow redirects once
        self.size = int(head.headers["Content-Length"])
        self.pos = 0
        self._cache: dict[int, bytes] = {}

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos, io.SEEK_END: self.size}[whence]
        self.pos = max(0, base + offset)
        return self.pos

    def _get(self, start: int, end: int) -> bytes:
        for attempt in range(self.retries):
            try:
                r = self.session.get(
                    self.url, headers={"Range": f"bytes={start}-{end - 1}"}, timeout=300
                )
                if r.status_code != 206:
                    raise RuntimeError(f"range request not honoured ({r.status_code})")
                if len(r.content) != end - start:
                    raise RuntimeError("short range response")
                return r.content
            except (requests.RequestException, RuntimeError) as err:
                if attempt == self.retries - 1:
                    raise
                log.warning("range %d-%d failed (%s); retrying", start, end, err)
                time.sleep(2**attempt)
        raise AssertionError("unreachable")

    def _block(self, k: int) -> bytes:
        if k not in self._cache:
            if len(self._cache) > 8:
                self._cache.pop(next(iter(self._cache)))
            start = k * self.block
            self._cache[k] = self._get(start, min(start + self.block, self.size))
        return self._cache[k]

    def readinto(self, b: bytearray | memoryview) -> int:  # type: ignore[override]
        n = min(len(b), self.size - self.pos)
        if n <= 0:
            return 0
        if n > 4 * self.block:  # large sequential read: one request, bypass the cache
            data = self._get(self.pos, self.pos + n)
        else:
            parts = []
            p, remaining = self.pos, n
            while remaining > 0:
                k, off = divmod(p, self.block)
                chunk = self._block(k)[off : off + remaining]
                parts.append(chunk)
                p += len(chunk)
                remaining -= len(chunk)
            data = b"".join(parts)
        b[: len(data)] = data
        self.pos += len(data)
        return len(data)


def list_members(url: str) -> list[zipfile.ZipInfo]:
    """Central-directory entries of a remote ZIP archive."""
    with zipfile.ZipFile(io.BufferedReader(RangeFile(url), buffer_size=BLOCK)) as zf:
        return zf.infolist()


def extract_member(url: str, member: str, dest: Path) -> Path:
    """Extract one member of a remote ZIP to ``dest`` (skipped when it already exists)."""
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    with zipfile.ZipFile(io.BufferedReader(RangeFile(url), buffer_size=BLOCK)) as zf:
        info = zf.getinfo(member)
        log.info("extracting %s (%.0f MB compressed)", member, info.compress_size / 1e6)
        with zf.open(info) as src, part.open("wb") as out:
            shutil.copyfileobj(src, out, length=BLOCK)  # CRC is checked by zipfile on EOF
    part.rename(dest)
    return dest
