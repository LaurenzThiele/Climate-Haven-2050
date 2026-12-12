"""Administrative regions (geoBoundaries ADM1/ADM2) and observed net migration on the H3 grid.

Scores stay on the H3 grid, whose ~1,770 km² cells match the resolution of the climate inputs
(0.25°). Regions are an aggregation layer on top: each region value is the population-weighted
mean of the cells it overlaps. Cell-region overlaps are measured in people, on a 5 arc-minute
raster:

* region membership is rasterised at 5′ (pixel centre inside the polygon);
* people per 5′ pixel come from HRSL (its ~1 km overview summed to 5′) where the cell
  population uses HRSL, and from the ISIMIP3b 2020 grid (15′, spread evenly over its nine 5′
  pixels) in the HRSL gap countries;
* ``overlap[c, r]`` = people in pixels shared by cell ``c`` and region ``r``. A small area term
  keeps unpopulated regions defined. Units too small to own a pixel centre fall back to the
  cell that contains their representative point.

Each cell's own population (``population`` in the baseline table) is then split across its
regions in proportion to these overlaps. The same machinery maps Niva et al. (2023) admin-2 net
migration rates onto the cells; only their attribute values are used, not their (GADM-derived)
polygons.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import scipy.sparse as sp
from numpy.typing import NDArray

from haven.grid.build import load_grid
from haven.grid.weights import RegularGrid
from haven.indicators.hexagg import cached_weights, rasterize_ids
from haven.paths import INTERIM_DIR, PROCESSED_DIR
from haven.sources.registry import source_file

log = logging.getLogger(__name__)

GRID_5MIN = RegularGrid(west=-180.0, south=-90.0, east=180.0, north=90.0, nx=4320, ny=2160)
REGIONS_DIR: Path = INTERIM_DIR / "regions"
MIGRATION_CELLS_PATH: Path = PROCESSED_DIR / "h3_r4_migration.parquet"
# People per km² added to every pixel so regions without people still get area weights.
AREA_EPS = 1e-6
# Years of the Niva et al. record.
MIGRATION_YEARS = 20


@dataclass
class Regions:
    """One admin level: attribute table plus a (cells × units) population-share matrix."""

    level: str
    units: pd.DataFrame  # name, iso3, shape_id[, adm1]; positional index = unit id
    share: sp.csr_matrix  # cells (baseline order) × units; each populated row sums to 1

    def weights(self, population: NDArray[np.floating]) -> sp.csc_matrix:
        """Unit × cell aggregation weights: each unit's people by cell, normalised per unit."""
        p = np.nan_to_num(np.asarray(population, dtype=np.float64))
        # A tiny floor keeps empty cells usable for regions that have no people at all.
        people = sp.diags(p + 1e-9) @ self.share
        tot = np.asarray(people.sum(axis=0)).ravel()
        return (people @ sp.diags(1.0 / np.where(tot > 0, tot, 1.0))).T.tocsc()

    def aggregate(
        self, values: NDArray[np.floating], population: NDArray[np.floating]
    ) -> NDArray[np.float64]:
        """Population-weighted mean of ``values`` per unit, ignoring NaN cells."""
        w = self.weights(population).tocsr()
        v = np.asarray(values, dtype=np.float64)
        ok = np.isfinite(v)
        num = w @ np.where(ok, v, 0.0)
        den = w @ ok.astype(np.float64)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(den > 0, num / den, np.nan)

    def population(self, population: NDArray[np.floating]) -> NDArray[np.float64]:
        """People per unit (cell population split by the shares)."""
        p = np.nan_to_num(np.asarray(population, dtype=np.float64))
        return np.asarray(self.share.T @ p).ravel()


def pixel_population() -> NDArray[np.float64]:
    """People per 5′ pixel (flattened, north-up), on the same sources as the cell population.

    HRSL (summed from its ~1 km overview) where the cell population uses HRSL; elsewhere the
    ISIMIP3b 2020 grid (15′, spread evenly over its nine 5′ pixels). A pixel counts as a gap
    pixel when most of its land area lies in cells whose population comes from ISIMIP.
    """
    from haven.indicators.population import hrsl_grid, population_h3
    from haven.indicators.ssp_population import YEARS, ssp_fields

    p15 = np.nan_to_num(ssp_fields("ssp245")[YEARS[0]].astype(np.float64))
    isimip = (np.repeat(np.repeat(p15, 3, axis=0), 3, axis=1) / 9.0).ravel()
    hrsl = hrsl_grid(GRID_5MIN, "5min")
    cells = load_grid(habitable_only=False)
    src = population_h3().set_index("h3")["pop_source"].reindex(cells["h3"])
    gap = (src == "isimip_2020").to_numpy(dtype=np.float64)
    w = cached_weights("grid_5min", GRID_5MIN, cells)  # land cells × pixels (km²)
    land = np.asarray(w.sum(axis=0)).ravel()
    gap_area = np.asarray(w.T @ gap).ravel()
    in_gap = gap_area > 0.5 * land
    return np.where(in_gap, isimip, hrsl)


def _overlap(units: gpd.GeoDataFrame, cache: str, base_h3: NDArray[np.object_]) -> sp.csr_matrix:
    """(cells in ``base_h3`` order × units) people-overlap matrix, cached."""
    path = REGIONS_DIR / f"{cache}.npz"
    if path.exists():
        m = sp.load_npz(path).tocsr()
        if m.shape == (len(base_h3), len(units)):
            return m
    cells = load_grid(habitable_only=False)
    w = cached_weights("grid_5min", GRID_5MIN, cells)  # land cells × pixels (km²)
    ids = rasterize_ids(units, GRID_5MIN).ravel()
    sel = np.nonzero(ids >= 0)[0]
    a = sp.csr_matrix(
        (np.ones(len(sel)), (sel, ids[sel])), shape=(len(ids), len(units))
    )  # pixel → unit
    px_area = np.repeat(GRID_5MIN.cell_area_km2(), GRID_5MIN.nx)
    density = pixel_population() / px_area + AREA_EPS
    m = (w @ sp.diags(density) @ a).tocsr()
    row = pd.Series(np.arange(len(cells)), index=cells["h3"].to_numpy())
    idx = row.reindex(base_h3).to_numpy()
    if np.isnan(idx.astype(float)).any():
        raise ValueError("baseline cells missing from the land grid")
    m = m[idx.astype(np.int64)].tocsr()
    # Units that own no pixel centre: attach to the cell containing their representative point.
    missing = np.nonzero(np.asarray(m.sum(axis=0)).ravel() == 0)[0]
    if len(missing):
        pos = {c: i for i, c in enumerate(base_h3)}
        pts = units.geometry.iloc[missing].representative_point()
        r, c = [], []
        for u, pt in zip(missing, pts, strict=True):
            cell = pos.get(h3.latlng_to_cell(pt.y, pt.x, 4))
            if cell is not None:
                r.append(cell)
                c.append(u)
        extra = sp.csr_matrix((np.full(len(r), 1e-9), (r, c)), shape=m.shape)
        m = (m + extra).tocsr()
        log.info(
            "%s: %d units own no 5′ pixel; %d attached by representative point",
            cache,
            len(missing),
            len(r),
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    sp.save_npz(path, m)
    return m


def _row_normalise(m: sp.csr_matrix) -> sp.csr_matrix:
    tot = np.asarray(m.sum(axis=1)).ravel()
    return (sp.diags(1.0 / np.where(tot > 0, tot, 1.0)) @ m).tocsr()


def load_units(level: str) -> gpd.GeoDataFrame:
    """geoBoundaries CGAZ units of ``level`` (``adm1`` or ``adm2``) with valid geometry."""
    gdf = gpd.read_file(source_file("geoboundaries", level))
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].reset_index(drop=True)
    gdf = gdf.rename(columns={"shapeName": "name", "shapeGroup": "iso3", "shapeID": "shape_id"})
    gdf["name"] = gdf["name"].fillna("").astype(str).str.strip()
    return gdf[["name", "iso3", "shape_id", "geometry"]]


def _country_of(r: Regions, base: pd.DataFrame) -> NDArray[np.object_]:
    """ISO3 of each unit from the cells holding most of its people (CGAZ tags can be wrong)."""
    iso = base["iso3"].fillna("").to_numpy()
    codes, inv = np.unique(iso, return_inverse=True)
    c = sp.csr_matrix(
        (
            np.nan_to_num(base["population"].to_numpy(dtype=np.float64)) + 1e-9,
            (inv, np.arange(len(iso))),
        ),
        shape=(len(codes), len(iso)),
    )
    by = (c @ r.share).toarray()  # countries × units
    best = codes[by.argmax(axis=0)]
    has = by.max(axis=0) > 1e-6
    out = np.where(has & (best != ""), best, r.units["iso3"].to_numpy())
    return np.asarray(out, dtype=object)


def save_regions(regions: dict[str, Regions]) -> None:
    """Persist unit tables and share matrices (data/interim/regions)."""
    REGIONS_DIR.mkdir(parents=True, exist_ok=True)
    for k, r in regions.items():
        r.units.to_parquet(REGIONS_DIR / f"{k}_units.parquet", index=False)
        sp.save_npz(REGIONS_DIR / f"{k}_share.npz", r.share)


def load_regions() -> dict[str, Regions]:
    """Regions written by ``haven regions`` (no geometry)."""
    out = {}
    for k in ("adm1", "adm2"):
        units = REGIONS_DIR / f"{k}_units.parquet"
        if not units.exists():
            raise FileNotFoundError(f"{units} missing: run `haven regions` first")
        out[k] = Regions(
            k, pd.read_parquet(units), sp.load_npz(REGIONS_DIR / f"{k}_share.npz").tocsr()
        )
    return out


def build_regions(base: pd.DataFrame) -> dict[str, Regions]:
    """ADM1 and ADM2 regions aligned with the baseline table."""
    h3s = base["h3"].to_numpy()
    out: dict[str, Regions] = {}
    adm1 = load_units("adm1")
    out["adm1"] = Regions(
        "adm1",
        adm1.drop(columns="geometry"),
        _row_normalise(_overlap(adm1, "adm1_overlap", h3s)),
    )
    adm2 = load_units("adm2")
    parent = gpd.sjoin(
        gpd.GeoDataFrame(geometry=adm2.geometry.representative_point(), crs=adm2.crs),
        adm1[["geometry"]],
        how="left",
        predicate="within",
    )
    parent = parent[~parent.index.duplicated()]["index_right"].reindex(adm2.index)
    # Coastlines differ slightly between the two levels: fall back to the nearest ADM1 unit.
    lost = parent.isna().to_numpy()
    if lost.any():
        eq = "EPSG:6933"
        pts = gpd.GeoDataFrame(
            geometry=adm2.geometry[lost].representative_point(), crs=adm2.crs
        ).to_crs(eq)
        near = gpd.sjoin_nearest(pts, adm1[["geometry"]].to_crs(eq), how="left")
        near = near[~near.index.duplicated()]["index_right"]
        parent.loc[near.index] = near.to_numpy()
        log.info("adm2: %d units matched to the nearest ADM1 unit", int(lost.sum()))
    units2 = adm2.drop(columns="geometry")
    units2["adm1"] = parent.fillna(-1).astype(np.int64).to_numpy()
    out["adm2"] = Regions("adm2", units2, _row_normalise(_overlap(adm2, "adm2_overlap", h3s)))
    for k, r in out.items():
        r.units["iso3"] = _country_of(r, base)
        pop = r.population(base["population"].to_numpy())
        log.info(
            "%s: %d units, %d with people, %.2f bn people assigned",
            k,
            len(r.units),
            int((pop > 0).sum()),
            pop.sum() / 1e9,
        )
    save_regions(out)
    return out


def niva_units() -> gpd.GeoDataFrame:
    """Niva et al. (2023) admin-2 units with annual net migration (per 1,000 people per year)."""
    gdf = gpd.read_file(source_file("niva_migration", "adm2"))
    years = [f"netMgr_{y}" for y in range(2000, 2000 + MIGRATION_YEARS)]
    gdf["net_migration"] = gdf[years].mean(axis=1)
    gdf["area_km2"] = gdf.geometry.to_crs("EPSG:6933").area.to_numpy() / 1e6
    keep = ["Country", "iso3", "NAME_1", "NAME_2", "GID_2", "net_migration", "area_km2", "geometry"]
    return gdf[keep].reset_index(drop=True)


def niva_regions(base: pd.DataFrame) -> Regions:
    """The Niva et al. admin-2 units as a region level (attributes only, no geometry kept)."""
    units = niva_units()
    share = _row_normalise(_overlap(units, "niva_overlap", base["h3"].to_numpy()))
    return Regions("niva", pd.DataFrame(units.drop(columns="geometry")), share)


def migration_cells(base: pd.DataFrame) -> pd.DataFrame:
    """Net migration 2000–2019 (per 1,000 people per year) on the baseline cells.

    Each cell takes the people-weighted mean of the rates of the Niva units it overlaps.
    """
    niva = niva_regions(base)
    share = niva.share
    rate = niva.units["net_migration"].to_numpy(dtype=np.float64)
    ok = np.isfinite(rate)
    num = share @ np.where(ok, rate, 0.0)
    den = share @ ok.astype(np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        cell = np.where(den > 0.5, num / den, np.nan)
    df = pd.DataFrame({"h3": base["h3"].to_numpy(), "net_migration": cell})
    pop = np.nan_to_num(base["population"].to_numpy(dtype=np.float64))
    fin = np.isfinite(cell)
    log.info(
        "net migration on cells: %.1f %% of people covered; population-weighted mean %.2f ‰/yr",
        100 * pop[fin].sum() / pop.sum(),
        np.average(cell[fin], weights=pop[fin]),
    )
    MIGRATION_CELLS_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(MIGRATION_CELLS_PATH, index=False)
    return df
