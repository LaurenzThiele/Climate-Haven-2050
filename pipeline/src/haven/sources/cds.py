"""Minimal client for the Copernicus Climate Data Store (CDS) retrieve API.

Requests go to ``cds.climate.copernicus.eu/api/retrieve/v1``. Authentication uses the
``PRIVATE-TOKEN`` header with the user's personal access token. Set ``CDSAPI_KEY`` in the
environment, or run behind a proxy that injects the header (as in the project's cloud
environment). Licences must have been accepted once on the dataset's web page.

Results are cached on disk under the request's hash, and the provider's MD5 checksum is verified.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import requests

from haven.paths import RAW_DIR
from haven.sources.http import fetch

log = logging.getLogger(__name__)

API = "https://cds.climate.copernicus.eu/api/retrieve/v1"
CDS_DIR: Path = RAW_DIR / "cds"


def _headers() -> dict[str, str]:
    key = os.environ.get("CDSAPI_KEY")
    return {"PRIVATE-TOKEN": key} if key else {}


def request_hash(dataset: str, inputs: dict[str, Any]) -> str:
    """Stable short hash of a request (dataset + sorted inputs)."""
    blob = json.dumps({"dataset": dataset, "inputs": inputs}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


QUEUE_RETRIES = 30
QUEUE_WAIT = 60.0


def _submit(s: requests.Session, dataset: str, inputs: dict[str, Any]) -> str:
    r = s.post(f"{API}/processes/{dataset}/execution", json={"inputs": inputs}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"CDS rejected request for {dataset}: {r.status_code} {r.text[:500]}")
    job = str(r.json()["jobID"])
    log.info("CDS %s job %s submitted", dataset, job)
    return job


def _wait(s: requests.Session, job: str, poll: float, max_wait: float) -> tuple[str, str]:
    """Poll a job until it ends; return (status, error detail)."""
    t0 = time.time()
    while True:
        st = s.get(f"{API}/jobs/{job}", timeout=120).json()["status"]
        if st == "successful":
            return st, ""
        if st in ("failed", "rejected", "dismissed", "deleted"):
            return st, s.get(f"{API}/jobs/{job}/results", timeout=120).text[:800]
        if time.time() - t0 > max_wait:
            raise TimeoutError(f"CDS job {job} still {st} after {max_wait:.0f}s")
        time.sleep(poll)


def retrieve(
    dataset: str,
    inputs: dict[str, Any],
    *,
    suffix: str = ".zip",
    poll: float = 10.0,
    max_wait: float = 6 * 3600.0,
) -> Path:
    """Submit a CDS request, wait for it and download the result (cached by request hash)."""
    dest = CDS_DIR / dataset / f"{request_hash(dataset, inputs)}{suffix}"
    if dest.exists():
        return dest
    s = requests.Session()
    s.headers.update(_headers())
    for attempt in range(QUEUE_RETRIES):
        job = _submit(s, dataset, inputs)
        status, detail = _wait(s, job, poll, max_wait)
        if status == "successful":
            break
        if "queued requests" in detail and attempt < QUEUE_RETRIES - 1:
            # The CDS caps queued requests per user and dataset; wait for a slot and resubmit.
            log.info("CDS queue full for %s; retrying in %.0f s", dataset, QUEUE_WAIT)
            time.sleep(QUEUE_WAIT)
            continue
        raise RuntimeError(f"CDS job {job} {status}: {detail}")
    asset = s.get(f"{API}/jobs/{job}/results", timeout=120).json()["asset"]["value"]
    log.info("CDS job %s done (%.1f MB)", job, asset["file:size"] / 1e6)
    path = fetch(asset["href"], dest, md5=asset.get("file:checksum"), use_lockfile=False)
    meta = dest.with_suffix(".request.json")
    meta.write_text(json.dumps({"dataset": dataset, "inputs": inputs}, indent=1, sort_keys=True))
    return path
