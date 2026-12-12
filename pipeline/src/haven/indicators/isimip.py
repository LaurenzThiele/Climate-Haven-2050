"""ISIMIP3b impact-model projections: crop yields (food) and burned area (fire).

ISIMIP3b runs impact models with five bias-adjusted CMIP6 GCMs (GFDL-ESM4, IPSL-CM6A-LR,
MPI-ESM1-2-HR, MRI-ESM2-0, UKESM1-0-LL) under SSP1-2.6, SSP3-7.0 and SSP5-8.5 at 0.5°. Files are
NetCDF4 with one chunk per time step, so we read only the needed years with HTTP range requests
(:class:`haven.sources.remotezip.RangeFile` via h5py) and cache one 0.5° field per file and
period.

Members are (impact model × GCM). For every member the change is computed against the SAME
member's historical run (1995–2014), as for the NEX indicators. SSP2-4.5 is not simulated; each
member's SSP2-4.5 field is interpolated between its SSP1-2.6 and SSP3-7.0 fields by global warming
level (:mod:`haven.scenarios`).

* **Crops** (GGCMI phase 3): rain-fed (``noirr``) yields of maize, rice (main season), soybean,
  spring and winter wheat with transient CO2 (``default``) and fixed 2015 management
  (``2015soc``), from LPJmL, EPIC-IIASA and PEPIC. Per member, the 2050 yield ratio is
  Σ_crops future / Σ_crops historical over crops whose historical rain-fed yield is at least
  ``MIN_YIELD`` t/ha (dry matter). The ratio scales the GAEZ baseline suitability.
* **Burned area**: total burned area (% of the grid cell per year) with fixed 2015 human
  influence (``2015soc``) in historical and future runs, so the change reflects climate (and CO2)
  only, from LPJmL5.7.10-fire, VISIT and BuRNN1.1. Absolute levels differ by up to 10x between
  models, so the baseline comes from BuRNN1.1 (trained on satellite burned area) and every
  member contributes its relative change (see ``TableBuilder.add_isimip_fire``).
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

import cftime
import h5py
import numpy as np
import requests
from numpy.typing import NDArray

from haven.grid.weights import RegularGrid, aggregate_mean
from haven.indicators.hexagg import cached_weights
from haven.paths import INTERIM_DIR, RAW_DIR
from haven.scenarios import interpolate_by_warming
from haven.sources.remotezip import RangeFile

log = logging.getLogger(__name__)

API = "https://data.isimip.org/api/v1/datasets/"
GCMS = ("gfdl-esm4", "ipsl-cm6a-lr", "mpi-esm1-2-hr", "mri-esm2-0", "ukesm1-0-ll")
SIM_SCENARIOS = ("ssp126", "ssp370", "ssp585")
HIST = (1995, 2014)
FUT = (2041, 2060)
CROP_MODELS = ("lpjml", "epic-iiasa", "pepic")
CROPS = ("mai", "ri1", "soy", "swh", "wwh")
FIRE_MODELS = ("lpjml5-7-10-fire", "visit", "burnn1-1")
# Observation-trained fire model whose historical runs set the burned-area baseline.
BASELINE_FIRE_MODEL = "burnn1-1"
WATER_MODELS = ("h08", "watergap2-2e", "miroc-integ-land")
MIN_YIELD = 0.5  # t/ha dry matter: below this a crop is not considered grown rain-fed
RATIO_CLIP = (0.0, 2.0)
FILL = 1e19
ISIMIP_GRID = RegularGrid(west=-180.0, south=-90.0, east=180.0, north=90.0, nx=720, ny=360)
INDEX_DIR: Path = RAW_DIR / "isimip"
CACHE_DIR: Path = INTERIM_DIR / "isimip"
_INDEX_LOCK = Lock()


def find_file(**spec: str) -> str:
    """URL of the single ISIMIP3b file matching ``spec`` (index cached on disk)."""
    key = "_".join(f"{k}={spec[k]}" for k in sorted(spec))
    path = INDEX_DIR / "index.json"
    with _INDEX_LOCK:
        index: dict[str, str] = json.loads(path.read_text()) if path.exists() else {}
        if key in index:
            return index[key]
        params = {"simulation_round": "ISIMIP3b", "page_size": "100", **spec}
        res = requests.get(API, params=params, timeout=120)
        res.raise_for_status()
        files = [f for d in res.json()["results"] for f in d["files"]]
        if len(files) != 1:
            raise RuntimeError(f"expected one ISIMIP3b file for {spec}, found {len(files)}")
        index[key] = str(files[0]["file_url"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(index, indent=1, sort_keys=True))
        return index[key]


def _years(time: NDArray[np.float64], units: str, calendar: str) -> NDArray[np.int64]:
    """Calendar year of each time value (CF ``days since`` or ISIMIP ``growing seasons since``)."""
    unit, _, origin = units.partition(" since ")
    if unit.startswith("growing season") or unit.startswith("year"):
        return (int(origin.split("-")[0]) + np.floor(time)).astype(np.int64)
    dates = cftime.num2date(time, units, calendar=calendar or "standard")
    return np.array([d.year for d in dates], dtype=np.int64)


def _attr(obj: h5py.Dataset, name: str) -> str:
    v = obj.attrs.get(name, b"")
    return v.decode() if isinstance(v, bytes) else str(v)


def annual_mean(url: str, var: str, years: tuple[int, int]) -> NDArray[np.float32]:
    """Mean annual value over ``years`` (monthly data summed per year), 0.5° north-up."""
    name = url.rsplit("/", 1)[-1].removesuffix(".nc")
    cache = CACHE_DIR / f"{name}__{years[0]}_{years[1]}.npy"
    if cache.exists():
        return np.load(cache)
    with h5py.File(RangeFile(url, block=1024 * 1024), "r") as f:
        t = f["time"]
        yr = _years(t[:].astype(np.float64), _attr(t, "units"), _attr(t, "calendar"))
        sel = np.flatnonzero((yr >= years[0]) & (yr <= years[1]))
        if len(np.unique(yr[sel])) != years[1] - years[0] + 1:
            raise ValueError(f"{name}: years {years} not fully covered")
        lat = f["lat"][:]
        if not (lat[0] > lat[-1] and len(lat) == ISIMIP_GRID.ny):
            raise ValueError(f"{name}: unexpected latitude axis")
        data = f[var][sel[0] : sel[-1] + 1].astype(np.float64)
    data[np.abs(data) >= FILL] = np.nan
    n_years = years[1] - years[0] + 1
    empty = np.all(np.isnan(data), axis=0)
    if len(sel) > n_years:  # sub-annual steps (monthly): annual total, averaged over years
        out = np.nansum(data, axis=0) / n_years
    else:
        with np.errstate(invalid="ignore"):
            out = np.nanmean(np.where(empty[None], 0.0, data), axis=0)
    out[empty] = np.nan
    out32 = out.astype(np.float32)
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.save(cache, out32)
    return out32


def _to_h3(field: NDArray[np.floating]) -> NDArray[np.float64]:
    w = cached_weights("isimip_0p5", ISIMIP_GRID)
    return aggregate_mean(w, np.asarray(field, dtype=np.float64))


def _member_fields(
    model: str, gcm: str, specs: dict[str, str], var: str
) -> dict[str, NDArray[np.float32]]:
    """Historical and future (per simulated scenario) period means for one member."""
    out = {
        "historical": annual_mean(
            find_file(model=model, climate_forcing=gcm, climate_scenario="historical", **specs),
            var,
            HIST,
        )
    }
    for s in SIM_SCENARIOS:
        url = find_file(model=model, climate_forcing=gcm, climate_scenario=s, **specs)
        out[s] = annual_mean(url, var, FUT)
    return out


def _with_ssp245(fields: dict[str, NDArray[np.float64]]) -> dict[str, NDArray[np.float64]]:
    fields["ssp245"] = interpolate_by_warming(fields["ssp126"], fields["ssp370"])
    return fields


def crop_yield_ratios(workers: int = 8) -> dict[str, NDArray[np.float64]]:
    """Per-member 2050 rain-fed yield ratios on the H3 grid: keys ``{scenario}__{model}__{gcm}``."""
    jobs = [(m, g, c) for m in CROP_MODELS for g in GCMS for c in CROPS]

    def run(job: tuple[str, str, str]) -> dict[str, NDArray[np.float32]]:
        m, g, c = job
        specs = {
            "variable": "yield",
            "crop": c,
            "irrigation": "noirr",
            "sens_scenario": "default",
            "soc_scenario": "2015soc",
        }
        return _member_fields(m, g, specs, f"yield-{c}-noirr")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = dict(zip(jobs, pool.map(run, jobs), strict=True))
    log.info("ISIMIP3b crops: %d model×GCM×crop runs read", len(results))
    out: dict[str, NDArray[np.float64]] = {}
    for m in CROP_MODELS:
        for g in GCMS:
            hist_sum = np.zeros((ISIMIP_GRID.ny, ISIMIP_GRID.nx))
            fut_sum = {s: np.zeros_like(hist_sum) for s in SIM_SCENARIOS}
            for c in CROPS:
                r = results[(m, g, c)]
                h = np.nan_to_num(r["historical"].astype(np.float64))
                grown = h >= MIN_YIELD
                hist_sum += np.where(grown, h, 0.0)
                for s in SIM_SCENARIOS:
                    fut_sum[s] += np.where(grown, np.nan_to_num(r[s].astype(np.float64)), 0.0)
            # Aggregate the sums (not the ratios) to H3, so well-cropped pixels dominate.
            h3_hist = _to_h3(hist_sum)
            fields = {}
            for s in SIM_SCENARIOS:
                with np.errstate(divide="ignore", invalid="ignore"):
                    ratio = np.where(h3_hist > 0, _to_h3(fut_sum[s]) / h3_hist, 1.0)
                fields[s] = np.clip(np.nan_to_num(ratio, nan=1.0), *RATIO_CLIP)
            for s, v in _with_ssp245(fields).items():
                out[f"{s}__{m}__{g}"] = v
    return out


def burned_area(workers: int = 6) -> dict[str, NDArray[np.float64]]:
    """Per-member burned area (% of cell per year) on the H3 grid.

    Keys ``historical__{model}__{gcm}`` and ``{scenario}__{model}__{gcm}``.
    """
    jobs = [(m, g) for m in FIRE_MODELS for g in GCMS]

    def run(job: tuple[str, str]) -> dict[str, NDArray[np.float32]]:
        m, g = job
        specs = {"variable": "burntarea", "soc_scenario": "2015soc", "time_step": "monthly"}
        if m != "burnn1-1":
            specs["sens_scenario"] = "default"
        return _member_fields(m, g, specs, "burntarea-total")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = dict(zip(jobs, pool.map(run, jobs), strict=True))
    out: dict[str, NDArray[np.float64]] = {}
    for (m, g), r in results.items():
        fields = {k: _to_h3(v) for k, v in r.items()}
        for s, v in _with_ssp245(fields).items():
            out[f"{s}__{m}__{g}"] = v
    log.info("ISIMIP3b burned area: %d members", len(results))
    return out


def runoff_ratios(scenario: str = "ssp370", workers: int = 6) -> dict[str, NDArray[np.float64]]:
    """Per-member 2050 / 1995–2014 ratio of total runoff (qtot) on the H3 grid (evaluation only).

    Three global hydrological models × five GCMs with fixed 2015 water use (``2015soc``).
    """
    jobs = [(m, g) for m in WATER_MODELS for g in GCMS]

    def run(job: tuple[str, str]) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
        m, g = job
        specs = {
            "variable": "qtot",
            "soc_scenario": "2015soc",
            "time_step": "monthly",
            "sector": "water_global",
        }
        h = annual_mean(
            find_file(model=m, climate_forcing=g, climate_scenario="historical", **specs),
            "qtot",
            HIST,
        )
        f = annual_mean(
            find_file(model=m, climate_forcing=g, climate_scenario=scenario, **specs), "qtot", FUT
        )
        return h, f

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = dict(zip(jobs, pool.map(run, jobs), strict=True))
    out = {}
    for (m, g), (h, f) in results.items():
        hh, ff = _to_h3(h), _to_h3(f)
        with np.errstate(divide="ignore", invalid="ignore"):
            out[f"{m}__{g}"] = np.where(hh > 0, ff / hh, np.nan)
    return out
