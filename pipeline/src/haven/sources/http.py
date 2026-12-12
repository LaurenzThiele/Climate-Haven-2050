"""Cached HTTP downloads with integrity checks.

Every file the pipeline downloads goes through :func:`fetch`, which

* skips the download when a cached copy with the expected checksum exists,
* streams to a temporary ``.part`` file and renames atomically on success,
* verifies an MD5 published by the data provider when one is available, and
* otherwise records a SHA-256 in ``config/checksums.lock.json`` on first
  download and verifies it on every later run (trust on first use), so a
  silently changed upstream file is detected.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from threading import RLock

import requests

from haven.paths import CONFIG_DIR

log = logging.getLogger(__name__)

LOCKFILE: Path = CONFIG_DIR / "checksums.lock.json"
_LOCK = RLock()
_CHUNK = 1 << 20


class ChecksumError(RuntimeError):
    """Raised when a downloaded file does not match its expected checksum."""


def file_digest(path: Path, algo: str = "sha256") -> str:
    """Return the hex digest of ``path`` using ``algo`` (``md5`` or ``sha256``)."""
    h = hashlib.new(algo)
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(_CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _load_lock() -> dict[str, str]:
    with _LOCK:
        if LOCKFILE.exists():
            data: dict[str, str] = json.loads(LOCKFILE.read_text())
            return data
        return {}


def _record_lock(url: str, digest: str) -> None:
    with _LOCK:
        lock: dict[str, str] = json.loads(LOCKFILE.read_text()) if LOCKFILE.exists() else {}
        if lock.get(url) != digest:
            lock[url] = digest
            tmp = LOCKFILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(sorted(lock.items())), indent=1) + "\n")
            tmp.replace(LOCKFILE)


def fetch(
    url: str,
    dest: Path,
    *,
    md5: str | None = None,
    use_lockfile: bool = True,
    retries: int = 4,
    timeout: float = 120.0,
) -> Path:
    """Download ``url`` to ``dest`` (cached) and verify its integrity.

    Args:
        url: Source URL (HTTPS).
        dest: Local destination path; parent directories are created.
        md5: Provider-published MD5. If given it is authoritative.
        use_lockfile: Record/verify a SHA-256 in the repository lockfile when no
            MD5 is given. Disable for very large transient files.
        retries: Attempts with exponential back-off on network errors.
        timeout: Per-request timeout in seconds.

    Returns:
        ``dest`` once it exists and has been verified.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and _verify(url, dest, md5, use_lockfile, raise_on_fail=False):
        return dest

    part = dest.with_suffix(dest.suffix + ".part")
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            with requests.get(url, stream=True, timeout=timeout) as r:
                r.raise_for_status()
                with part.open("wb") as fh:
                    for block in r.iter_content(_CHUNK):
                        fh.write(block)
            part.replace(dest)
            _verify(url, dest, md5, use_lockfile, raise_on_fail=True)
            return dest
        except ChecksumError:
            dest.unlink(missing_ok=True)
            raise
        except (requests.RequestException, OSError) as err:
            last_err = err
            wait = 2**attempt
            log.warning("download failed (%s), retry %d in %ds: %s", err, attempt + 1, wait, url)
            time.sleep(wait)
    part.unlink(missing_ok=True)
    raise RuntimeError(f"failed to download {url} after {retries} attempts") from last_err


def _verify(
    url: str, dest: Path, md5: str | None, use_lockfile: bool, *, raise_on_fail: bool
) -> bool:
    if md5 is not None:
        ok = file_digest(dest, "md5") == md5.lower()
    elif use_lockfile:
        digest = file_digest(dest, "sha256")
        known = _load_lock().get(url)
        if known is None:
            _record_lock(url, digest)
            ok = True
        else:
            ok = known == digest
    else:
        ok = dest.stat().st_size > 0
    if not ok and raise_on_fail:
        raise ChecksumError(f"checksum mismatch for {url} -> {dest}")
    return ok
