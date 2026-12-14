"""Independent validation of the NEX-GDDP baseline against ERA5 (WeatherBench 2, 1.5°, daily).

The bias-adjusted NEX-GDDP historical ensemble median (our baseline) is compared with ERA5 over
the same sampled years (1995, 1997 … 2013) for four indicators that ERA5 daily aggregates support:
annual mean temperature, annual precipitation, hot days (Tmax > 35 °C) and frost days
(Tmin < 0 °C). ERA5 is sampled at each H3 cell centre from its 1.5° grid; because ERA5 at this
resolution smooths extremes and topography, differences in hot-spot and mountain cells are
expected and are partly a resolution effect rather than a NEX bias.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
from numpy.typing import NDArray

from haven.config import load_climate
from haven.paths import INTERIM_DIR, PROCESSED_DIR
from haven.sources.registry import load_sources
from haven.tables import BASELINE_PATH

log = logging.getLogger(__name__)

ERA5_CLIM_PATH: Path = INTERIM_DIR / "era5" / "era5_baseline_clim.nc"
VALIDATION_PATH: Path = PROCESSED_DIR / "validation_era5.csv"
VALIDATION_CELLS_PATH: Path = PROCESSED_DIR / "h3_r4_validation_era5.parquet"
PAIRS = {
    "mean_temp": "tmean",
    "annual_precip": "prcptot",
    "hot_days": "tx_gt35",
    "frost_days": "tn_lt0",
}


def era5_climatology() -> xr.Dataset:
    """ERA5 annual indices averaged over the sampled baseline years (cached NetCDF)."""
    if ERA5_CLIM_PATH.exists():
        return xr.open_dataset(ERA5_CLIM_PATH).load()
    url = load_sources()["era5_weatherbench2"].base_url
    assert url is not None
    ds = xr.open_zarr(url, storage_options={"token": "anon"})
    years = load_climate().periods["baseline"].years
    per_year = []
    for y in years:
        sub = ds[
            [
                "2m_temperature_max",
                "2m_temperature_min",
                "2m_temperature",
                "total_precipitation_24hr",
            ]
        ]
        sub = sub.sel(time=slice(f"{y}-01-01", f"{y}-12-31")).load()
        tx = sub["2m_temperature_max"] - 273.15
        tn = sub["2m_temperature_min"] - 273.15
        per_year.append(
            xr.Dataset(
                {
                    "tx_gt35": (tx > 35.0).sum("time").astype("float32"),
                    "tn_lt0": (tn < 0.0).sum("time").astype("float32"),
                    "tmean": (sub["2m_temperature"] - 273.15).mean("time").astype("float32"),
                    "prcptot": (sub["total_precipitation_24hr"].clip(min=0) * 1000.0)
                    .sum("time")
                    .astype("float32"),
                }
            )
        )
        log.info("ERA5 year %d processed", y)
    clim = xr.concat(per_year, dim="year").mean("year")
    ERA5_CLIM_PATH.parent.mkdir(parents=True, exist_ok=True)
    clim.to_netcdf(ERA5_CLIM_PATH)
    return clim


def sample_at(
    clim: xr.Dataset, var: str, lat: NDArray[np.float64], lon: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Nearest 1.5° ERA5 value at each (lat, lon)."""
    da = clim[var]
    lons = np.mod(lon, 360.0)
    vals = da.sel(
        latitude=xr.DataArray(lat, dims="p"),
        longitude=xr.DataArray(lons, dims="p"),
        method="nearest",
    )
    return np.asarray(vals.values, dtype=np.float64)


def run_validation() -> pd.DataFrame:
    """Per-indicator bias statistics (global and by latitude band); cell-level differences."""
    base = pd.read_parquet(BASELINE_PATH)
    clim = era5_climatology()
    lat, lon = base["lat"].to_numpy(), base["lon"].to_numpy()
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
        era = sample_at(clim, var, lat, lon)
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
