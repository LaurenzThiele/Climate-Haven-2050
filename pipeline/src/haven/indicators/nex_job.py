"""Stream NEX-GDDP-CMIP6 daily files and reduce them to annual indices on land points.

One *job* is a (model, scenario, year). For each job the four daily variables are downloaded in
parallel, MD5-verified against NASA's published index, reduced with
:func:`haven.indicators.daily_indices.annual_indices` and deleted. The result is a small compressed
``.npz`` file of annual index values on the 265,272 land points of the 0.25° grid. Jobs are
idempotent: completed outputs are skipped, so an interrupted run resumes where it stopped.
"""

from __future__ import annotations

import logging
import shutil
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import h5py
import numpy as np
import xarray as xr
from numpy.typing import NDArray

from haven.config import ClimateConfig, load_climate
from haven.indicators.daily_indices import annual_indices
from haven.paths import INTERIM_DIR, RAW_DIR
from haven.sources.http import fetch
from haven.sources.nex_gddp import md5_index, object_key, object_url

log = logging.getLogger(__name__)

ANNUAL_DIR: Path = INTERIM_DIR / "nex_annual"
TMP_DIR: Path = RAW_DIR / "nex_gddp" / "tmp"
LANDMASK_PATH: Path = ANNUAL_DIR / "landmask.npz"
FILL_THRESHOLD = 1e19  # provider fill value is 1e20
DAY_BLOCK = 61  # days decoded at once (bounds memory to ~0.3 GB per variable)
POINT_BLOCK = 30_000  # land points per index computation block


def output_path(model: str, scenario: str, year: int) -> Path:
    """Location of the annual-index file for one job."""
    return ANNUAL_DIR / model / scenario / f"{year}.npz"


def _read_land(
    path: Path, var: str, mask: NDArray[np.bool_] | None
) -> tuple[NDArray[np.float32], NDArray[np.bool_]]:
    """Read a daily variable and keep only land points (``mask``; derived if ``None``)."""
    with h5py.File(path, "r") as f:
        dset = f[var]
        n_time = dset.shape[0]
        if mask is None:
            first = dset[0]
            mask = np.isfinite(first) & (first < FILL_THRESHOLD)
        out = np.empty((n_time, int(mask.sum())), dtype=np.float32)
        for i in range(0, n_time, DAY_BLOCK):
            block = dset[i : i + DAY_BLOCK]
            sub = block[:, mask]
            sub[sub >= FILL_THRESHOLD] = np.nan
            out[i : i + DAY_BLOCK] = sub
    return out, mask


def _months(path: Path) -> NDArray[np.int64]:
    coder = xr.coders.CFDatetimeCoder(use_cftime=True)
    with xr.open_dataset(path, engine="h5netcdf", decode_times=coder) as ds:
        return np.array([t.month for t in ds.time.values], dtype=np.int64)


def _indices_chunked(
    data: dict[str, NDArray[np.float32]], months: NDArray[np.int64]
) -> dict[str, NDArray[np.float64]]:
    """Run :func:`annual_indices` over blocks of points to bound peak memory (~1 GB)."""
    n_pts = data["tasmax"].shape[1]
    parts: list[dict[str, NDArray[np.float64]]] = []
    for i in range(0, n_pts, POINT_BLOCK):
        sl = slice(i, i + POINT_BLOCK)
        parts.append(
            annual_indices(
                data["tasmax"][:, sl],
                data["tasmin"][:, sl],
                data["pr"][:, sl],
                data["hurs"][:, sl],
                months,
            )
        )
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}


def ensure_landmask(cfg: ClimateConfig) -> NDArray[np.bool_]:
    """Derive (once) the provider's land mask and grid from a reference file."""
    if LANDMASK_PATH.exists():
        return np.load(LANDMASK_PATH)["mask"]
    model = cfg.models[0]
    key = object_key(cfg, model, "historical", "tasmax", 2000)
    md5 = md5_index(cfg.base_url, cfg.md5_index).get(key)
    path = fetch(object_url(cfg, key), TMP_DIR / Path(key).name, md5=md5, use_lockfile=False)
    with h5py.File(path, "r") as f:
        first = f["tasmax"][0]
        lat = f["lat"][:]
        lon = f["lon"][:]
    mask = np.isfinite(first) & (first < FILL_THRESHOLD)
    LANDMASK_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(LANDMASK_PATH, mask=mask, lat=lat, lon=lon)
    path.unlink(missing_ok=True)
    return mask


def run_job(model_name: str, scenario: str, year: int) -> str:
    """Process one (model, scenario, year). Returns a short status string."""
    cfg = load_climate()
    out = output_path(model_name, scenario, year)
    if out.exists():
        return f"skip {model_name} {scenario} {year}"
    t0 = time.time()
    model = next(m for m in cfg.models if m.name == model_name)
    index = md5_index(cfg.base_url, cfg.md5_index)
    mask = np.load(LANDMASK_PATH)["mask"]
    workdir = TMP_DIR / f"{model_name}_{scenario}_{year}"
    workdir.mkdir(parents=True, exist_ok=True)

    def _download(var: str) -> Path:
        key = object_key(cfg, model, scenario, var, year)
        md5 = index.get(key)
        if md5 is None:
            raise KeyError(f"no MD5 published for {key}")
        return fetch(object_url(cfg, key), workdir / Path(key).name, md5=md5, use_lockfile=False)

    try:
        with ThreadPoolExecutor(max_workers=len(cfg.variables)) as pool:
            paths = dict(zip(cfg.variables, pool.map(_download, cfg.variables), strict=True))
        t_dl = time.time() - t0
        data = {v: _read_land(p, v, mask)[0] for v, p in paths.items()}
        months = _months(paths["tasmax"])
        idx = _indices_chunked(data, months)
        del data
        n_missing = int(np.isnan(idx["tmean"]).sum())
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp.npz")
        arrays: dict[str, Any] = {k: v.astype(np.float32) for k, v in idx.items()}
        arrays["n_days"] = np.int16(months.size)
        np.savez_compressed(tmp, **arrays)
        tmp.replace(out)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return (
        f"done {model_name} {scenario} {year}: {months.size} days, dl {t_dl:.0f}s, "
        f"total {time.time() - t0:.0f}s, missing pts {n_missing}"
    )


def run_all(workers: int = 3, models: list[str] | None = None) -> None:
    """Run every pending job of the ensemble with ``workers`` parallel processes."""
    cfg = load_climate()
    md5_index(cfg.base_url, cfg.md5_index)
    ensure_landmask(cfg)
    jobs = [j for j in cfg.jobs() if (models is None or j[0] in models)]
    pending = [j for j in jobs if not output_path(*j).exists()]
    log.info("NEX-GDDP jobs: %d total, %d pending", len(jobs), len(pending))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(run_job, *j): j for j in pending}
        failed: list[tuple[str, str, int]] = []
        for i, fut in enumerate(as_completed(futures), 1):
            try:
                log.info("[%d/%d] %s", i, len(pending), fut.result())
            except Exception:
                log.exception("job failed: %s", futures[fut])
                failed.append(futures[fut])
    if failed:
        raise RuntimeError(f"{len(failed)} NEX jobs failed (re-run to retry): {failed}")
