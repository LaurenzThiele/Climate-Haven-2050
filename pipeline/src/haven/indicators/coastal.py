"""Coastal flood exposure: share of a cell's land at or below an extreme coastal water level.

Method (a transparent "bathtub" model at ~90 m):

1. **Ocean mask.** Natural Earth non-land, excluding the Caspian Sea (an endorheic lake 28 m below
   sea level that Natural Earth leaves out of both its land and lake layers).
2. **Coastal zone.** Cells that touch the ocean plus two H3 rings inland (~80 km), so low-lying
   deltas extending inland (Bengal, Mekong, Nile) are included while far-inland depressions are
   not. Pixels below −10 m are also ignored: no coastal polder is that deep (the lowest, in the
   Netherlands, reach about −7 m), whereas inland depressions near coasts (Dead Sea) are.
3. **Elevation histograms.** Every Copernicus GLO-90 tile overlapping the coastal zone is read at
   full resolution together with its water-body mask (WBM); land pixels (WBM = 0) are binned by
   elevation per H3 cell, weighted by pixel area. Any water level can then be evaluated without
   re-reading the DEM.
4. **Exposure.** ``share(h) = land area with elevation ≤ h / cell land area``, where
   ``h = present 1-in-100-year extreme still-water level + regional sea-level rise``, both taken
   from the nearest point of their dataset to the cell centre:

   * Extreme water level: the 100-year return level of total water level (tide + surge) from the
     Global Tide and Surge Model reanalysis, 1985–2014, at ~43,000 coastal stations (Copernicus
     C3S, Muis et al. 2020/2023).
   * Sea-level rise: IPCC AR6 regional relative sea-level projections for 2050 relative to
     1995–2014 (medium confidence, 1° grid; median and 17th/83rd percentiles), which include
     ocean dynamics, ice-mass fingerprints and vertical land motion (Garner et al. 2021;
     Fox-Kemper et al. 2021).

Limitations (documented): DSM elevations include buildings and canopy (underestimates exposure in
cities and forests), no flood defences (overestimates exposure behind dikes, e.g. the Netherlands),
no wave set-up, and no hydrological connectivity beyond the coastal-zone rule.
"""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import rasterio
from numpy.typing import NDArray
from rasterio.features import rasterize
from scipy import ndimage

from haven.grid.build import load_grid, rasterize_layer, zonal_mean
from haven.indicators.dem import (
    GDAL_ENV,
    tile_list,
    tile_origin,
    tile_url,
)
from haven.paths import INTERIM_DIR, RAW_DIR
from haven.sources.registry import natural_earth

log = logging.getLogger(__name__)

HIST_PATH: Path = INTERIM_DIR / "coastal" / "elevation_histograms.parquet"
OCEAN_STEP = 1.0 / 60.0
CASPIAN_POINT = (50.5, 42.0)  # lon, lat inside the Caspian Sea
MIN_ELEV = -10.0
# Elevation bin edges (m): fine resolution near sea level where thresholds are evaluated.
BIN_EDGES: NDArray[np.float64] = np.concatenate(
    [[MIN_ELEV, -5.0, -2.0, -1.0], np.arange(0.0, 6.0001, 0.1), [7.0, 8.0, 10.0, 15.0, 20.0]]
)
COASTAL_RINGS = 2

SLR_QUANTILES = {"p17": 0.17, "p50": 0.5, "p83": 0.83}
AR6_ZIP = "ar6-regional-confidence/regional/confidence_output_files/medium_confidence"
GTSM_DATASET = "sis-water-level-change-indicators-cmip6"
GTSM_REQUEST = {
    "variable": ["total_water_level"],
    "derived_variable": ["absolute_value"],
    "product_type": ["reanalysis"],
    "statistic": ["100_year"],
    "confidence_interval": ["best_fit"],
    "experiment": ["historical"],
    "period": ["1985_2014"],
}
# Nearest-point searches beyond this distance are treated as missing.
MAX_MATCH_KM = 400.0
AR6_GRID_MIN_ID = 1_000_000_000  # AR6 location ids at or above this are 1° grid points


def ocean_raster() -> NDArray[np.uint8]:
    """1′ global raster: 1 = ocean (non-land excluding the Caspian), 0 otherwise."""
    land = rasterize_layer(gpd.read_file(natural_earth("land")), OCEAN_STEP)
    water = land == 0
    labels, _ = ndimage.label(water)
    lon, lat = CASPIAN_POINT
    row = int((90.0 - lat) / OCEAN_STEP)
    col = int((lon + 180.0) / OCEAN_STEP)
    caspian = labels[row, col]
    if caspian == 0:
        raise RuntimeError("Caspian reference point is not water in the land raster")
    water[labels == caspian] = False
    return water.astype(np.uint8)


def coastal_zone(cells: gpd.GeoDataFrame, ocean_frac: NDArray[np.float64]) -> NDArray[np.bool_]:
    """Land cells touching the ocean, expanded by ``COASTAL_RINGS`` H3 rings."""
    touching = set(cells.loc[ocean_frac > 0, "h3"])
    zone: set[str] = set()
    for c in touching:
        zone.update(h3.grid_disk(c, COASTAL_RINGS))
    return cells["h3"].isin(zone).to_numpy()


def _tile_box(name: str) -> tuple[float, float, float, float]:
    lat, lon = tile_origin(name)
    return lon, lat, lon + 1.0, lat + 1.0


def _tile_histograms(
    name: str, zone_cells: gpd.GeoDataFrame
) -> list[tuple[str, NDArray[np.float64]]]:
    """Per-cell elevation histograms (km² per bin) of land pixels in one DEM tile."""
    west, south, east, north = _tile_box(name)
    sub = zone_cells.cx[west:east, south:north]
    if sub.empty:
        return []
    base = tile_url(name).rsplit("/", 1)[0]
    with rasterio.Env(**GDAL_ENV):
        with rasterio.open(f"/vsicurl/{tile_url(name)}") as ds:
            dem = ds.read(1)
            transform = ds.transform
        wbm_name = name.removesuffix("_DEM") + "_WBM.tif"
        wbm_url = f"/vsicurl/{base}/AUXFILES/{wbm_name}"
        with rasterio.open(wbm_url) as ds:
            wbm = ds.read(1)
    if wbm.shape != dem.shape:
        raise RuntimeError(f"WBM/DEM shape mismatch in {name}")
    owner = rasterize(
        ((g, i) for i, g in enumerate(sub.geometry)),
        out_shape=dem.shape,
        transform=transform,
        fill=-1,
        dtype="int32",
    )
    rows = np.arange(dem.shape[0])
    lat_rows = transform.f + (rows + 0.5) * transform.e
    px_area = (
        (6371.0088 * np.radians(abs(transform.e)))
        * (6371.0088 * np.radians(transform.a))
        * np.cos(np.radians(lat_rows))
    )
    area = np.broadcast_to(px_area[:, None], dem.shape)
    keep = (owner >= 0) & (wbm == 0) & (dem >= MIN_ELEV)
    out: list[tuple[str, NDArray[np.float64]]] = []
    idx = owner[keep]
    elev = dem[keep]
    a = area[keep]
    bins = np.clip(np.searchsorted(BIN_EDGES, elev, side="right") - 1, 0, len(BIN_EDGES) - 1)
    # Last bin collects everything above the top edge.
    for i in np.unique(idx):
        sel = idx == i
        hist = np.bincount(bins[sel], weights=a[sel], minlength=len(BIN_EDGES))
        out.append((sub["h3"].iloc[i], hist))
    return out


def build_histograms(workers: int = 24) -> Path:
    """Read every coastal-zone DEM tile and store per-cell elevation histograms."""
    if HIST_PATH.exists():
        return HIST_PATH
    os.environ.update(GDAL_ENV)
    cells = load_grid(habitable_only=False)
    ocean = ocean_raster()
    ocean_frac = zonal_mean(ocean, cells)
    zone = coastal_zone(cells, ocean_frac)
    zone_cells = cells.loc[zone, ["h3", "geometry"]].reset_index(drop=True)
    tiles = [
        t
        for t in tile_list()
        if not zone_cells.cx[
            _tile_box(t)[0] : _tile_box(t)[2], _tile_box(t)[1] : _tile_box(t)[3]
        ].empty
    ]
    log.info(
        "coastal zone: %d cells (%d touch ocean); %d DEM tiles to read",
        int(zone.sum()),
        int((ocean_frac > 0).sum()),
        len(tiles),
    )
    acc: dict[str, NDArray[np.float64]] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for k, result in enumerate(pool.map(lambda t: _tile_histograms(t, zone_cells), tiles), 1):
            for cell, hist in result:
                acc[cell] = acc.get(cell, 0.0) + hist
            if k % 500 == 0:
                log.info("coastal DEM tiles: %d/%d", k, len(tiles))
    df = pd.DataFrame.from_dict(
        acc, orient="index", columns=[f"b{i:03d}" for i in range(len(BIN_EDGES))]
    )
    df.index.name = "h3"
    df = df.reset_index()
    ocean_df = pd.DataFrame({"h3": cells["h3"], "ocean_frac": ocean_frac, "coastal_zone": zone})
    df = ocean_df.merge(df, on="h3", how="left")
    HIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(HIST_PATH, index=False)
    return HIST_PATH


def share_below(
    hist: NDArray[np.float64], land_area: NDArray[np.float64], level: float | NDArray[np.float64]
) -> NDArray[np.float64]:
    """Share of land area at or below ``level`` metres (scalar or per cell), linear within bins."""
    edges = np.append(BIN_EDGES, BIN_EDGES[-1] + 1e9)
    lower, upper = edges[:-1], edges[1:]
    lvl = np.broadcast_to(np.asarray(level, dtype=np.float64), (hist.shape[0],))[:, None]
    frac_in_bin = np.clip((lvl - lower[None, :]) / (upper - lower)[None, :], 0.0, 1.0)
    below = np.nansum(hist * frac_in_bin, axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        share = np.where(land_area > 0, below / land_area, np.nan)
    return np.clip(share, 0.0, 1.0)


def nearest_values(
    lat: NDArray[np.float64],
    lon: NDArray[np.float64],
    src_lat: NDArray[np.float64],
    src_lon: NDArray[np.float64],
    values: NDArray[np.float64],
    max_km: float = MAX_MATCH_KM,
) -> NDArray[np.float64]:
    """Values (rows of ``values``) of the nearest finite source point; NaN beyond ``max_km``."""
    from sklearn.neighbors import BallTree

    vals = np.asarray(values, dtype=np.float64)
    vals2 = vals.reshape(len(vals), -1)
    ok = np.isfinite(vals2).all(axis=1)
    tree = BallTree(np.radians(np.c_[src_lat[ok], src_lon[ok]]), metric="haversine")
    dist, idx = tree.query(np.radians(np.c_[lat, lon]), k=1)
    out = vals2[ok][idx[:, 0]].copy()
    out[dist[:, 0] * 6371.0088 > max_km] = np.nan
    return out.reshape((len(lat), *vals.shape[1:]))


def ar6_slr_2050(scenario: str) -> pd.DataFrame:
    """AR6 regional relative sea-level change in 2050 (m) at 1° grid points (p17/p50/p83)."""
    import xarray as xr

    from haven.sources.registry import load_sources
    from haven.sources.remotezip import extract_member

    cache = INTERIM_DIR / "coastal" / f"ar6_slr_2050_{scenario}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = load_sources()["ar6_sea_level"].files["regional_confidence"]
    name = f"total_{scenario}_medium_confidence_values.nc"
    nc = extract_member(url, f"{AR6_ZIP}/{scenario}/{name}", RAW_DIR / "ar6_sea_level" / name)
    with xr.open_dataset(nc) as ds:
        if ds["sea_level_change"].attrs.get("units") != "mm":
            raise ValueError("unexpected AR6 sea-level units")
        grid = ds["locations"].to_numpy() >= AR6_GRID_MIN_ID
        sel = ds["sea_level_change"].sel(years=2050, quantiles=list(SLR_QUANTILES.values()))
        v = sel.transpose("locations", "quantiles").to_numpy()[grid] / 1000.0
        df = pd.DataFrame({"lat": ds["lat"].to_numpy()[grid], "lon": ds["lon"].to_numpy()[grid]})
    for k, key in enumerate(SLR_QUANTILES):
        df[key] = v[:, k]
    df = df.dropna().reset_index(drop=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(cache, index=False)
    return df


def gtsm_rp100() -> pd.DataFrame:
    """GTSM 1985–2014 100-year total water level (m above mean sea level) per station."""
    import zipfile

    import xarray as xr

    from haven.sources.cds import retrieve

    archive = retrieve(GTSM_DATASET, GTSM_REQUEST)
    with zipfile.ZipFile(archive) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".nc"))
        target = archive.with_suffix("") / name
        if not target.exists():
            zf.extract(name, target.parent)
    with xr.open_dataset(target) as ds:
        if ds["return_mean_water_level"].attrs.get("units") != "m":
            raise ValueError("unexpected GTSM units")
        return pd.DataFrame(
            {
                "lat": ds["station_y_coordinate"].to_numpy(),
                "lon": ds["station_x_coordinate"].to_numpy(),
                "esl100": ds["return_mean_water_level"].to_numpy(),
            }
        ).dropna()


def coastal_exposure_h3(scenarios: list[str] | None = None) -> pd.DataFrame:
    """Coastal exposure share for the baseline and 2050 (p17/p50/p83 regional sea-level rise)."""
    from haven.config import load_climate

    scenarios = scenarios or load_climate().periods["future"].scenarios
    df = pd.read_parquet(build_histograms())
    cells = load_grid(habitable_only=False)[["h3", "lat", "lon", "land_frac", "area_km2"]]
    df = cells.merge(df, on="h3", how="left")
    bins = [c for c in df.columns if c.startswith("b") and c[1:].isdigit()]
    hist = df[bins].to_numpy(dtype=np.float64)
    land_area = df["land_frac"].to_numpy() * df["area_km2"].to_numpy()
    # Cells outside the coastal zone have no exposure (0); inside, missing histogram = no DEM data.
    inside = df["coastal_zone"].fillna(False).to_numpy(dtype=bool)
    lat, lon = df["lat"].to_numpy(), df["lon"].to_numpy()
    out = pd.DataFrame({"h3": df["h3"]})

    esl = np.full(len(df), np.nan)
    g = gtsm_rp100()
    esl[inside] = nearest_values(
        lat[inside], lon[inside], g["lat"].to_numpy(), g["lon"].to_numpy(), g["esl100"].to_numpy()
    )
    log.info(
        "GTSM 100-yr level over %d coastal cells: median %.2f m, %d unmatched",
        int(inside.sum()),
        float(np.nanmedian(esl[inside])),
        int(np.isnan(esl[inside]).sum()),
    )

    def _share(level: NDArray[np.float64]) -> NDArray[np.float64]:
        s = share_below(np.nan_to_num(hist), land_area, np.nan_to_num(level))
        s[~inside] = 0.0
        s[inside & (~np.isfinite(hist).any(axis=1) | ~np.isfinite(level))] = np.nan
        return s

    out["baseline"] = _share(esl)
    out["esl100_m"] = esl
    for scen in scenarios:
        a = ar6_slr_2050(scen)
        slr = np.full((len(df), len(SLR_QUANTILES)), np.nan)
        slr[inside] = nearest_values(
            lat[inside],
            lon[inside],
            a["lat"].to_numpy(),
            a["lon"].to_numpy(),
            a[list(SLR_QUANTILES)].to_numpy(),
        )
        log.info(
            "AR6 %s 2050 regional SLR over coastal cells: median %.2f m (p5 %.2f, p95 %.2f)",
            scen,
            *np.nanpercentile(slr[inside, 1], [50, 5, 95]),
        )
        for k, stat in enumerate(SLR_QUANTILES):
            out[f"{scen}_{stat}"] = _share(esl + slr[:, k])
        out[f"{scen}_slr_m"] = slr[:, 1]
    out["ocean_frac"] = df["ocean_frac"].to_numpy()
    return out
