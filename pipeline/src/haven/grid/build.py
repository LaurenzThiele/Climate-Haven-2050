"""Build the land H3 grid with its habitability mask.

Steps:

1. Rasterise Natural Earth 1:10m land, lakes and glaciated areas on a 1′ grid.
2. For every H3 cell at the configured resolution compute the exact coverage-weighted land, lake
   and ice fractions (``exactextract``); keep cells with any land.
3. Attach the mean land elevation from the Copernicus DEM mosaic.
4. Flag cells as habitable when they satisfy every criterion in ``config/grid.yaml``.

Output: ``data/processed/h3_r4_grid.parquet`` (GeoParquet, one row per land cell).
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import yaml
from exactextract import exact_extract
from exactextract.raster import NumPyRasterSource
from numpy.typing import NDArray
from rasterio.features import rasterize
from rasterio.transform import from_origin

from haven.config import StrictModel
from haven.grid.h3grid import all_cells, cells_to_geodataframe
from haven.indicators.dem import build_mosaic
from haven.paths import CONFIG_DIR, PROCESSED_DIR
from haven.sources.registry import natural_earth

log = logging.getLogger(__name__)

GRID_PATH: Path = PROCESSED_DIR / "h3_r4_grid.parquet"


class MaskConfig(StrictModel):
    """Habitability thresholds."""

    min_land_frac: float
    max_ice_frac: float
    max_elevation_m: float
    min_lat: float


class GridConfig(StrictModel):
    """``config/grid.yaml``."""

    resolution: int
    raster_step_deg: float
    mask: MaskConfig


def load_grid_config(path: Path = CONFIG_DIR / "grid.yaml") -> GridConfig:
    """Load the grid configuration."""
    return GridConfig.model_validate(yaml.safe_load(path.read_text()))


def rasterize_layer(gdf: gpd.GeoDataFrame, step: float) -> NDArray[np.uint8]:
    """Burn polygons into a global binary raster (pixel centre inside polygon)."""
    ny, nx = round(180 / step), round(360 / step)
    transform = from_origin(-180.0, 90.0, step, step)
    return rasterize(
        ((g, 1) for g in gdf.geometry if g is not None and not g.is_empty),
        out_shape=(ny, nx),
        transform=transform,
        fill=0,
        dtype="uint8",
    )


def zonal_mean(
    raster: NDArray[np.floating] | NDArray[np.uint8], cells: gpd.GeoDataFrame
) -> NDArray[np.float64]:
    """Coverage-weighted mean of a global (-180..180, -90..90) raster for each cell polygon."""
    src = NumPyRasterSource(
        raster.astype(np.float32), xmin=-180.0, ymin=-90.0, xmax=180.0, ymax=90.0, nodata=np.nan
    )
    df = exact_extract(src, cells[["geometry"]], ["mean"], output="pandas")
    return df["mean"].to_numpy(dtype=np.float64)


def habitability(df: pd.DataFrame, mask: MaskConfig) -> pd.DataFrame:
    """Apply the habitability criteria; adds boolean ``habitable`` and a ``mask_reason`` string."""
    reasons = pd.Series("", index=df.index, dtype=object)
    rules = {
        "little_land": df["land_frac"] < mask.min_land_frac,
        "ice": df["ice_frac"] > mask.max_ice_frac,
        "high_elevation": df["elev_mean_m"].fillna(-1e9) > mask.max_elevation_m,
        "south_of_coverage": df["lat"] < mask.min_lat,
    }
    for name, hit in rules.items():
        reasons[hit] = reasons[hit].where(reasons[hit] == "", reasons[hit] + ";") + name
    out = df.copy()
    out["mask_reason"] = reasons
    out["habitable"] = reasons == ""
    return out


def build_grid() -> Path:
    """Build and save the land grid with the habitability mask."""
    cfg = load_grid_config()
    step = cfg.raster_step_deg
    land = gpd.read_file(natural_earth("land"))
    lakes = gpd.read_file(natural_earth("lakes"))
    ice = gpd.read_file(natural_earth("glaciated"))
    log.info("rasterising Natural Earth layers at %.4f°", step)
    land_r = rasterize_layer(land, step)
    lake_r = rasterize_layer(lakes, step)
    ice_r = rasterize_layer(ice, step)
    land_r[lake_r == 1] = 0  # Natural Earth land includes the area of large lakes

    log.info("building all H3 cells at resolution %d", cfg.resolution)
    cells = cells_to_geodataframe(all_cells(cfg.resolution))
    cells["land_frac"] = zonal_mean(land_r, cells)
    cells = cells[cells["land_frac"] > 0].reset_index(drop=True)
    log.info("%d cells contain land", len(cells))
    cells["ice_frac"] = zonal_mean(ice_r, cells)

    dem_path = build_mosaic()
    with rasterio.open(dem_path) as ds:
        dem = ds.read(1)
    # Mean over land pixels only (ocean is 0 m in the DEM and would bias coastal cells low).
    land_2min = rasterize_layer(land, 180.0 / dem.shape[0])
    dem[land_2min == 0] = np.nan
    cells["elev_mean_m"] = zonal_mean(dem, cells)

    cells = gpd.GeoDataFrame(habitability(cells, cfg.mask), geometry="geometry", crs="EPSG:4326")
    GRID_PATH.parent.mkdir(parents=True, exist_ok=True)
    cells.to_parquet(GRID_PATH, index=False)
    log.info(
        "grid saved: %d land cells, %d habitable; mask reasons: %s",
        len(cells),
        int(cells["habitable"].sum()),
        cells.loc[~cells["habitable"], "mask_reason"].value_counts().to_dict(),
    )
    return GRID_PATH


def load_grid(habitable_only: bool = True) -> gpd.GeoDataFrame:
    """Read the grid GeoParquet."""
    gdf = gpd.read_parquet(GRID_PATH)
    if habitable_only:
        gdf = gdf[gdf["habitable"]].reset_index(drop=True)
    return gdf
