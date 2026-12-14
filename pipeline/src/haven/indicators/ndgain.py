"""ND-GAIN readiness: a country-level measure of capacity to adapt (economic, governance, social).

The ND-GAIN Country Index zip contains ``resources/readiness/readiness.csv`` with one row per
country (``ISO3``, ``Name``) and one column per year. We use the latest year with data for each
country. gain.nd.edu refuses automated downloads, so the zip must be placed manually at
``data/raw/ndgain/`` (see config/sources.yaml); a missing file is an error, not a silent fallback.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from haven.paths import RAW_DIR
from haven.sources.registry import load_sources

READINESS_MEMBER = "readiness/readiness.csv"


def ndgain_zip() -> Path:
    url = load_sources()["ndgain"].files["country_index"]
    path = RAW_DIR / "ndgain" / Path(url).name
    if not path.exists():
        raise FileNotFoundError(
            f"ND-GAIN zip not found at {path}. gain.nd.edu blocks automated downloads: download "
            f"{url} in a browser and place it there, or set adaptive_capacity.source to "
            "gdp_per_capita in config/scoring.yaml."
        )
    return path


def latest_readiness(table: pd.DataFrame) -> pd.Series:
    """Latest non-missing readiness value per ISO3 code from the wide ND-GAIN table."""
    years = sorted((c for c in table.columns if str(c).isdigit()), key=int)
    if not years or "ISO3" not in table.columns:
        raise ValueError("unexpected ND-GAIN readiness table layout")
    vals = table.set_index("ISO3")[years].apply(pd.to_numeric, errors="coerce")
    return vals.ffill(axis=1).iloc[:, -1].dropna()


def readiness_by_iso3() -> pd.Series:
    """ND-GAIN readiness (0–1, higher = more ready) indexed by ISO3."""
    with zipfile.ZipFile(ndgain_zip()) as zf:
        member = next((n for n in zf.namelist() if n.endswith(READINESS_MEMBER)), None)
        if member is None:
            raise ValueError(f"{READINESS_MEMBER} not found in the ND-GAIN archive")
        table = pd.read_csv(io.BytesIO(zf.read(member)))
    out = latest_readiness(table)
    if not ((out >= 0) & (out <= 1)).all():
        raise ValueError("ND-GAIN readiness outside 0–1")
    return out.astype(np.float64)
