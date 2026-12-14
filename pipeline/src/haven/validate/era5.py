"""Independent validation of the NEX-GDDP baseline against ERA5 at 0.25° (Copernicus CDS).

The bias-adjusted NEX-GDDP historical ensemble median (our baseline) is compared with ERA5 over
the same sampled years (1995, 1997 … 2013) for four indicators:

* hot days (Tmax > 35 °C) and frost days (Tmin < 0 °C) from the ERA5 post-processed *daily
  statistics* (daily maximum / minimum of hourly 2 m temperature, UTC days), requested one month
  at a time and reduced to monthly exceedance counts immediately (the raw daily fields, ~60 MB per
  variable and month, are not kept);
* annual mean temperature and annual precipitation from ERA5 *monthly means*.

ERA5 grid points are averaged (cos-latitude weighted) within each H3 cell, so the comparison is at
the same ~40 km scale as our grid. NEX-GDDP was bias-adjusted towards GMFD, not ERA5, so the two
are independent estimates; ERA5's precipitation and temperature extremes have known regional
biases, and remaining differences are not necessarily NEX errors.
"""

from __future__ import annotations

import calendar
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import h3
import numpy as np
import pandas as pd
import xarray as xr
from numpy.typing import NDArray

from haven.config import load_climate
from haven.paths import INTERIM_DIR, PROCESSED_DIR
from haven.sources.cds import retrieve
from haven.tables import BASELINE_PATH

log = logging.getLogger(__name__)

ERA5_DIR: Path = INTERIM_DIR / "era5"
ERA5_CLIM_PATH: Path = ERA5_DIR / "era5_025_baseline_clim.nc"
VALIDATION_PATH: Path = PROCESSED_DIR / "validation_era5.csv"
VALIDATION_CELLS_PATH: Path = PROCESSED_DIR / "h3_r4_validation_era5.parquet"
PAIRS = {
    "mean_temp": "tmean",
    "annual_precip": "prcptot",
    "hot_days": "tx_gt35",
    "frost_days": "tn_lt0",
}
DAILY = "derived-era5-single-levels-daily-statistics"
MONTHLY = "reanalysis-era5-single-levels-monthly-means"
# (variable, daily statistic, threshold °C, exceed-above?)
DAILY_COUNTS = {
    "tx_gt35": ("2m_temperature", "daily_maximum", 35.0, True),
    "tn_lt0": ("2m_temperature", "daily_minimum", 0.0, False),
}


def _single_var(ds: xr.Dataset) -> xr.DataArray:
    names = [v for v in ds.data_vars if ds[v].ndim >= 2]
    if len(names) != 1:
        raise ValueError(f"expected one data variable, found {names}")
    return ds[names[0]]


def monthly_count(key: str, year: int, month: int) -> NDArray[np.float32]:
    """Days in one month exceeding the threshold of ``key`` (0.25° grid, ERA5 orientation)."""
    cache = ERA5_DIR / "counts" / f"{key}_{year}{month:02d}.npy"
    if cache.exists():
        return np.load(cache)
    var, stat, thr, above = DAILY_COUNTS[key]
    ndays = calendar.monthrange(year, month)[1]
    inputs = {
        "product_type": "reanalysis",
        "variable": [var],
        "year": str(year),
        "month": [f"{month:02d}"],
        "day": [f"{d:02d}" for d in range(1, ndays + 1)],
        "daily_statistic": stat,
        "time_zone": "utc+00:00",
        "frequency": "1_hourly",
    }
    path = retrieve(DAILY, inputs, suffix=".nc")
    with xr.open_dataset(path) as ds:
        da = _single_var(ds)
        if da.attrs.get("units") != "K" or da.shape[0] != ndays:
            raise ValueError(f"unexpected ERA5 daily field {da.shape} {da.attrs.get('units')}")
        t = da.to_numpy() - 273.15
    count = (t > thr if above else t < thr).sum(axis=0).astype(np.float32)
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.save(cache, count)
    path.unlink()  # raw daily fields are large; the counts are all we need
    return count


def monthly_means(year: int) -> xr.Dataset:
    """ERA5 monthly mean 2 m temperature (K) and total precipitation (m/day) for one year."""
    inputs = {
        "product_type": ["monthly_averaged_reanalysis"],
        "variable": ["2m_temperature", "total_precipitation"],
        "year": [str(year)],
        "month": [f"{m:02d}" for m in range(1, 13)],
        "time": ["00:00"],
        "data_format": "netcdf",
        "download_format": "unarchived",
    }
    return xr.open_dataset(retrieve(MONTHLY, inputs, suffix=".nc")).load()


def era5_climatology(workers: int = 4) -> xr.Dataset:
    """ERA5 annual indices averaged over the sampled baseline years (cached NetCDF, 0.25°)."""
    if ERA5_CLIM_PATH.exists():
        return xr.open_dataset(ERA5_CLIM_PATH).load()
    years = load_climate().periods["baseline"].years
    jobs = [(k, y, m) for k in DAILY_COUNTS for y in years for m in range(1, 13)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        counts = list(pool.map(lambda j: monthly_count(*j), jobs))
    out: dict[str, NDArray[np.float64]] = {}
    for k in DAILY_COUNTS:
        sel = [c for (key, _, _), c in zip(jobs, counts, strict=True) if key == k]
        out[k] = np.sum(sel, axis=0) / len(years)
    tmean, prcp = [], []
    for y in years:
        ds = monthly_means(y)
        days = np.array([calendar.monthrange(y, m)[1] for m in range(1, 13)], dtype=float)
        t = ds["t2m"].to_numpy() - 273.15
        p = ds["tp"].to_numpy() * 1000.0
        tmean.append(np.tensordot(days / days.sum(), t, axes=1))
        prcp.append(np.tensordot(days, p, axes=1))
        lat, lon = ds["latitude"].to_numpy(), ds["longitude"].to_numpy()
    out["tmean"] = np.mean(tmean, axis=0)
    out["prcptot"] = np.mean(prcp, axis=0)
    clim = xr.Dataset(
        {k: (("latitude", "longitude"), v.astype(np.float32)) for k, v in out.items()},
        coords={"latitude": lat, "longitude": lon},
    )
    ERA5_CLIM_PATH.parent.mkdir(parents=True, exist_ok=True)
    clim.to_netcdf(ERA5_CLIM_PATH)
    return clim


def cell_means(
    clim: xr.Dataset, cells: pd.Series, lat: NDArray[np.float64], lon: NDArray[np.float64]
) -> dict[str, NDArray[np.float64]]:
    """Cos-latitude-weighted mean of ERA5 points within each H3 cell (nearest point if none)."""
    glat, glon = np.meshgrid(
        clim["latitude"].to_numpy(), clim["longitude"].to_numpy(), indexing="ij"
    )
    plon = np.where(glon > 180.0, glon - 360.0, glon).ravel()
    plat = glat.ravel()
    res = h3.get_resolution(cells.iloc[0])
    ids = np.array([h3.latlng_to_cell(a, b, res) for a, b in zip(plat, plon, strict=True)])
    pos = pd.Series(np.arange(len(cells)), index=cells.to_numpy())
    idx = pos.reindex(ids).to_numpy()
    inside = np.isfinite(idx)
    w = np.cos(np.radians(plat))[inside]
    k = idx[inside].astype(np.int64)
    wsum = np.bincount(k, weights=w, minlength=len(cells))
    out = {}
    for var in clim.data_vars:
        v = clim[var].to_numpy().ravel()[inside].astype(np.float64)
        with np.errstate(invalid="ignore", divide="ignore"):
            m = np.bincount(k, weights=w * v, minlength=len(cells)) / wsum
        empty = wsum == 0
        if empty.any():
            near = clim[var].sel(
                latitude=xr.DataArray(lat[empty], dims="p"),
                longitude=xr.DataArray(np.mod(lon[empty], 360.0), dims="p"),
                method="nearest",
            )
            m[empty] = near.to_numpy()
        out[str(var)] = m
    log.info(
        "ERA5 0.25°: %d cells averaged, %d by nearest point",
        int((wsum > 0).sum()),
        int((wsum == 0).sum()),
    )
    return out


def run_validation() -> pd.DataFrame:
    """Per-indicator bias statistics (global and by latitude band); cell-level differences."""
    base = pd.read_parquet(BASELINE_PATH)
    clim = era5_climatology()
    lat, lon = base["lat"].to_numpy(), base["lon"].to_numpy()
    era_cells = cell_means(clim, base["h3"], lat, lon)
    cells = pd.DataFrame({"h3": base["h3"]})
    rows = []
    bands = [
        (-60, -23.5, "southern extratropics"),
        (-23.5, 23.5, "tropics"),
        (23.5, 50, "northern mid-latitudes"),
        (50, 90, "northern high latitudes"),
    ]
    w = base["area_km2"].to_numpy() * base["land_frac"].to_numpy()
    for ind, var in PAIRS.items():
        nex = base[f"{ind}__base"].to_numpy()
        era = era_cells[var]
        cells[f"{ind}__nex"] = nex
        cells[f"{ind}__era5"] = era
        cells[f"{ind}__diff"] = nex - era
        for lo, hi, name in [(-90, 90, "global"), *bands]:
            sel = (lat >= lo) & (lat < hi) & np.isfinite(nex) & np.isfinite(era)
            d = nex[sel] - era[sel]
            ww = w[sel] / w[sel].sum()
            rows.append(
                {
                    "indicator": ind,
                    "region": name,
                    "n_cells": int(sel.sum()),
                    "mean_nex": float(np.sum(ww * nex[sel])),
                    "mean_era5": float(np.sum(ww * era[sel])),
                    "bias": float(np.sum(ww * d)),
                    "rmse": float(np.sqrt(np.sum(ww * d**2))),
                    "pearson_r": float(np.corrcoef(nex[sel], era[sel])[0, 1]),
                }
            )
    out = pd.DataFrame(rows)
    out.to_csv(VALIDATION_PATH, index=False, float_format="%.3f")
    cells.to_parquet(VALIDATION_CELLS_PATH, index=False)
    log.info("ERA5 validation:\n%s", out[out["region"] == "global"].to_string(index=False))
    return out
