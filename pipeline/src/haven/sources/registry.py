"""Access to the dataset registry in ``config/sources.yaml``."""

from __future__ import annotations

import zipfile
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import Field

from haven.config import StrictModel
from haven.paths import CONFIG_DIR, RAW_DIR
from haven.sources.http import fetch

SHAPEFILE_PARTS = (".shp", ".shx", ".dbf", ".prj", ".cpg")


class SourceSpec(StrictModel):
    """One external dataset and its provenance."""

    name: str
    url: str
    licence: str
    citation: str
    base_url: str | None = None
    files: dict[str, str] = Field(default_factory=dict)


@lru_cache(maxsize=1)
def load_sources(path: Path = CONFIG_DIR / "sources.yaml") -> dict[str, SourceSpec]:
    """Load and validate the source registry."""
    raw = yaml.safe_load(path.read_text())["sources"]
    return {k: SourceSpec.model_validate(v) for k, v in raw.items()}


def natural_earth(layer: str) -> Path:
    """Download (cached) a Natural Earth shapefile layer and return the ``.shp`` path."""
    src = load_sources()["natural_earth"]
    rel = src.files[layer]
    out_dir = RAW_DIR / "natural_earth"
    for ext in SHAPEFILE_PARTS:
        name = Path(rel).name + ext
        try:
            fetch(f"{src.base_url}/{rel}{ext}", out_dir / name)
        except RuntimeError:
            if ext == ".cpg":  # optional sidecar
                continue
            raise
    return out_dir / (Path(rel).name + ".shp")


def source_file(source: str, key: str, subdir: str | None = None) -> Path:
    """Download (cached) a file listed under ``files`` of a source."""
    src = load_sources()[source]
    url = src.files[key]
    return fetch(url, RAW_DIR / (subdir or source) / Path(url).name)


def unzip(archive: Path, dest: Path | None = None) -> Path:
    """Extract ``archive`` once (idempotent) and return the extraction directory."""
    dest = dest or archive.with_suffix("")
    marker = dest / ".extracted"
    if not marker.exists():
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as zf:
            for member in zf.namelist():
                target = (dest / member).resolve()
                if not str(target).startswith(str(dest.resolve())):
                    raise ValueError(f"unsafe path in archive: {member}")
            zf.extractall(dest)
        marker.touch()
    return dest
