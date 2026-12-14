"""Canonical filesystem locations used throughout the pipeline.

All paths are derived from the repository root so the pipeline behaves the same
from any working directory. The data root can be overridden with ``HAVEN_DATA``
(useful for putting the large raw cache on another disk).
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT: Path = Path(__file__).resolve().parents[3]
CONFIG_DIR: Path = REPO_ROOT / "config"
DATA_DIR: Path = Path(os.environ.get("HAVEN_DATA", REPO_ROOT / "data"))
RAW_DIR: Path = DATA_DIR / "raw"
INTERIM_DIR: Path = DATA_DIR / "interim"
PROCESSED_DIR: Path = DATA_DIR / "processed"
DOCS_DIR: Path = REPO_ROOT / "docs"
FIGURES_DIR: Path = DOCS_DIR / "figures"
WEB_DATA_DIR: Path = REPO_ROOT / "web" / "public" / "data"
WEB_REF_DIR: Path = REPO_ROOT / "web" / "tests" / "fixtures"


def ensure_dirs() -> None:
    """Create the standard data directories if they do not exist yet."""
    for d in (RAW_DIR, INTERIM_DIR, PROCESSED_DIR, FIGURES_DIR):
        d.mkdir(parents=True, exist_ok=True)
