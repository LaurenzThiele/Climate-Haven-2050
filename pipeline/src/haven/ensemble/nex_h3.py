"""Model climatologies on the H3 grid from the per-year NEX-GDDP index files.

For each (model, scenario) the sampled annual index fields are averaged over years on the native
0.25° land points, re-gridded to a north-up −180…180° raster and aggregated to H3 cells with exact
area weights. A few small-island cells contain no NEX land point; they take the value of the
nearest cell with data if it lies within ``FILL_MAX_KM`` (documented in the methodology).
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from sklearn.neighbors import BallTree

from haven.config import ClimateConfig, load_climate
from haven.grid.build import load_grid
from haven.grid.weights import RegularGrid, aggregate_mean
from haven.indicators.hexagg import cached_weights
from haven.indicators.nex_job import ANNUAL_DIR, LANDMASK_PATH, output_path
from haven.paths import INTERIM_DIR

log = logging.getLogger(__name__)

NEX_GRID = RegularGrid(west=-180.0, south=-60.0, east=180.0, north=90.0, nx=1440, ny=600)
CLIM_DIR: Path = INTERIM_DIR / "nex_h3"
FILL_MAX_KM = 100.0
EARTH_KM = 6371.0088


def to_north_up(field: NDArray[np.floating]) -> NDArray[np.float64]:
    """Convert a NEX (lat ascending, lon 0…360) field to north-up, lon −180…180."""
    if field.shape != (NEX_GRID.ny, NEX_GRID.nx):
        raise ValueError(f"unexpected NEX field shape {field.shape}")
    return np.asarray(np.roll(field[::-1, :], NEX_GRID.nx // 2, axis=1), dtype=np.float64)


def unpack(values: NDArray[np.floating], mask: NDArray[np.bool_]) -> NDArray[np.float64]:
    """Scatter land-point values back onto the full NEX grid (NaN elsewhere)."""
    full = np.full(mask.shape, np.nan)
    full[mask] = values
    return full


def nearest_fill(
    values: NDArray[np.float64],
    lat: NDArray[np.float64],
    lon: NDArray[np.float64],
    max_km: float = FILL_MAX_KM,
) -> NDArray[np.float64]:
    """Fill NaN cells with the nearest valid cell's value within ``max_km`` (great-circle)."""
    out = values.copy()
    bad = ~np.isfinite(out)
    if not bad.any() or bad.all():
        return out
    pts = np.radians(np.column_stack([lat, lon]))
    tree = BallTree(pts[~bad], metric="haversine")
    dist, idx = tree.query(pts[bad], k=1)
    src = out[~bad][idx[:, 0]]
    src[dist[:, 0] * EARTH_KM > max_km] = np.nan
    out[bad] = src
    return out


def climatology_path(model: str, scenario: str) -> Path:
    """Cached H3 climatology table for one model and scenario."""
    return CLIM_DIR / f"{model}__{scenario}.parquet"


def model_climatology(
    model: str, scenario: str, years: list[int], *, allow_partial: bool = False
) -> pd.DataFrame:
    """H3 climatology (mean over ``years``) of every annual index for one model/scenario."""
    path = climatology_path(model, scenario)
    files = [output_path(model, scenario, y) for y in years]
    present = [f for f in files if f.exists()]
    if len(present) < len(files) and not allow_partial:
        missing = [f.stem for f in files if not f.exists()]
        raise FileNotFoundError(f"{model} {scenario}: missing years {missing}")
    if not present:
        raise FileNotFoundError(f"{model} {scenario}: no annual files")
    if path.exists() and len(present) == len(files):
        return pd.read_parquet(path)
    mask = np.load(LANDMASK_PATH)["mask"]
    first = np.load(present[0])
    keys = [k for k in first.files if k != "n_days"]
    sums = {k: np.zeros(int(mask.sum())) for k in keys}
    for f in present:
        d = np.load(f)
        for k in keys:
            sums[k] += d[k].astype(np.float64)
    cells = load_grid(habitable_only=False)
    w = cached_weights("nex_0p25", NEX_GRID, cells)
    lat = cells["lat"].to_numpy()
    lon = cells["lon"].to_numpy()
    out = {"h3": cells["h3"].to_numpy()}
    for k in keys:
        clim = sums[k] / len(present)
        h3vals = aggregate_mean(w, to_north_up(unpack(clim, mask)))
        out[k] = nearest_fill(h3vals, lat, lon)
    df = pd.DataFrame(out)
    df.attrs["n_years"] = len(present)
    if len(present) == len(files):
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(path, index=False)
    log.info("climatology %s %s: %d years", model, scenario, len(present))
    return df


def all_climatologies(
    cfg: ClimateConfig | None = None, *, allow_partial: bool = False
) -> dict[tuple[str, str], pd.DataFrame]:
    """Climatologies for every model × {historical, future scenarios} that has data."""
    cfg = cfg or load_climate()
    out: dict[tuple[str, str], pd.DataFrame] = {}
    periods = [(s, p.years) for p in cfg.periods.values() for s in p.scenarios]
    for m in cfg.model_names:
        for scen, years in periods:
            try:
                out[(m, scen)] = model_climatology(m, scen, years, allow_partial=allow_partial)
            except FileNotFoundError as err:
                if not allow_partial:
                    raise
                log.warning("skipping: %s", err)
    return out


def available_models(clims: dict[tuple[str, str], pd.DataFrame], scenarios: list[str]) -> list[str]:
    """Models that have historical and all requested future climatologies."""
    models = sorted({m for m, _ in clims})
    return [m for m in models if all((m, s) in clims for s in ["historical", *scenarios])]


__all__ = ["ANNUAL_DIR", "NEX_GRID", "all_climatologies", "available_models", "model_climatology"]
