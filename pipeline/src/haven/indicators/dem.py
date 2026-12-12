"""Copernicus DEM GLO-90: a coarse global elevation mosaic for the habitability mask.

Each 1°×1° Cloud-Optimised GeoTIFF is read at its internal 4× overview through HTTP range requests
(~150 KB per tile instead of ~2 MB) and block-averaged to 2 arc-minutes. The ~26,000 tiles are read
concurrently. Note: the public GLO-90 release omits tiles over Armenia and Azerbaijan; those cells
receive no elevation and are therefore not excluded by the elevation criterion (all their land is
well below 4,000 m on average).
"""

from __future__ import annotations

import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.transform import from_origin

from haven.paths import INTERIM_DIR, RAW_DIR
from haven.sources.http import fetch
from haven.sources.registry import load_sources

log = logging.getLogger(__name__)

GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_MULTIPLEX": "YES",
    "GDAL_HTTP_MAX_RETRY": "5",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "VSI_CACHE": "FALSE",
}
TILE_RE = re.compile(r"Copernicus_DSM_COG_30_([NS])(\d{2})_00_([EW])(\d{3})_00_DEM")
MOSAIC_PATH: Path = INTERIM_DIR / "dem" / "copdem90_mean_2min.tif"
PX_PER_DEG = 30  # 2 arc-minutes


def tile_list() -> list[str]:
    """Names of all GLO-90 tiles (from the provider's ``tileList.txt``)."""
    base = load_sources()["copernicus_dem"].base_url
    path = fetch(f"{base}/tileList.txt", RAW_DIR / "copernicus_dem" / "tileList.txt")
    return [ln.strip() for ln in path.read_text().splitlines() if TILE_RE.fullmatch(ln.strip())]


def tile_origin(name: str) -> tuple[int, int]:
    """(south latitude, west longitude) of a tile's 1° box."""
    m = TILE_RE.fullmatch(name)
    if m is None:
        raise ValueError(name)
    lat = int(m.group(2)) * (1 if m.group(1) == "N" else -1)
    lon = int(m.group(4)) * (1 if m.group(3) == "E" else -1)
    return lat, lon


def tile_url(name: str, base: str | None = None) -> str:
    """HTTPS URL of a tile's DEM COG."""
    base = base or load_sources()["copernicus_dem"].base_url
    return f"{base}/{name}/{name}.tif"


def _read_tile_coarse(name: str) -> tuple[str, NDArray[np.float32] | None]:
    try:
        with rasterio.Env(**GDAL_ENV), rasterio.open(f"/vsicurl/{tile_url(name)}") as ds:
            arr = ds.read(1, out_shape=(PX_PER_DEG, PX_PER_DEG), resampling=Resampling.average)
        return name, arr.astype(np.float32)
    except rasterio.errors.RasterioIOError as err:
        log.warning("tile %s unreadable: %s", name, err)
        return name, None


def build_mosaic(workers: int = 32) -> Path:
    """Build (once) the global 2′ mean-elevation GeoTIFF from all GLO-90 tiles."""
    if MOSAIC_PATH.exists():
        return MOSAIC_PATH
    os.environ.update(GDAL_ENV)
    names = tile_list()
    mosaic = np.full((180 * PX_PER_DEG, 360 * PX_PER_DEG), np.nan, dtype=np.float32)
    failed: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, (name, arr) in enumerate(pool.map(_read_tile_coarse, names), 1):
            if arr is None:
                failed.append(name)
                continue
            lat, lon = tile_origin(name)
            r0 = (90 - (lat + 1)) * PX_PER_DEG
            c0 = (lon + 180) * PX_PER_DEG
            mosaic[r0 : r0 + PX_PER_DEG, c0 : c0 + PX_PER_DEG] = arr
            if i % 2000 == 0:
                log.info("DEM tiles read: %d/%d", i, len(names))
    if len(failed) > 0.001 * len(names):
        raise RuntimeError(f"{len(failed)} DEM tiles failed: {failed[:10]} ...")
    MOSAIC_PATH.parent.mkdir(parents=True, exist_ok=True)
    profile = {
        "driver": "GTiff",
        "height": mosaic.shape[0],
        "width": mosaic.shape[1],
        "count": 1,
        "dtype": "float32",
        "crs": "EPSG:4326",
        "nodata": np.nan,
        "compress": "deflate",
        "tiled": True,
        "predictor": 3,
        "transform": from_origin(-180.0, 90.0, 1.0 / PX_PER_DEG, 1.0 / PX_PER_DEG),
    }
    with rasterio.open(MOSAIC_PATH, "w", **profile) as dst:
        dst.write(mosaic, 1)
    log.info("DEM mosaic written (%d tiles, %d failed)", len(names), len(failed))
    return MOSAIC_PATH
