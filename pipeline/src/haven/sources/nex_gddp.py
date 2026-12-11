"""NASA NEX-GDDP-CMIP6 v2.0 on the AWS Open Data registry.

Daily, 0.25° BCSD-downscaled and bias-adjusted CMIP6 output (Thrasher et al. 2022, Scientific
Data 9:262). The bias adjustment is trained on the Princeton Global Meteorological Forcing dataset
(GMFD), so the historical runs share the observational reference's climatology at each grid cell.

We never keep the raw daily files: each (model, scenario, year) is streamed, reduced to annual
indices on land points only, and deleted (see :mod:`haven.indicators.nex_job`).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from haven.config import ClimateConfig, ModelSpec
from haven.paths import RAW_DIR
from haven.sources.http import fetch


def object_key(
    cfg: ClimateConfig, model: ModelSpec, scenario: str, variable: str, year: int
) -> str:
    """S3 object key of one daily file."""
    fname = (
        f"{variable}_day_{model.name}_{scenario}_{model.member}_{model.grid}_{year}"
        f"{cfg.version_suffix}.nc"
    )
    return f"NEX-GDDP-CMIP6/{model.name}/{scenario}/{model.member}/{variable}/{fname}"


def object_url(cfg: ClimateConfig, key: str) -> str:
    """HTTPS URL for an object key."""
    return f"{cfg.base_url}/{key}"


@lru_cache(maxsize=1)
def md5_index(base_url: str, index_name: str) -> dict[str, str]:
    """Download (cached) and parse the provider's MD5 index into ``{key: md5}``."""
    path = fetch(f"{base_url}/{index_name}", RAW_DIR / "nex_gddp" / index_name, use_lockfile=False)
    return parse_md5_index(path)


def parse_md5_index(path: Path) -> dict[str, str]:
    """Parse ``md5sum``-format lines (``<md5>  <key>``)."""
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2:
            out[parts[1]] = parts[0]
    return out
