"""Local house prices on the H3 grid: growth and relative price level, from official open data.

Every source is reduced to the same two numbers per source unit (a county, a district, a 1 km
grid cell, a region):

* ``growth``: nominal house-price growth in % per year, log-annualised between ``Y0`` and
  ``Y1`` (or the nearest years the source covers, recorded per source);
* ``level``: the price level in the latest year, in the source's own unit (€/m², £ per sale,
  an index has none).

Units reach the H3 cells either through the Niva et al. admin-2 polygons (GADM-derived; units
are matched by name within a country, the same cells × units people-overlap as net migration)
or, for gridded sources, by the coordinates of their points. Within each country the cell
values are then expressed relative to the national population-weighted mean of the same
source (``rel_growth`` in percentage points, ``rel_level`` as a ratio), which makes sources with
different units and measures comparable inside a country. Comparisons across countries use
only ``growth``.

The finest source wins where several cover a cell (list order in ``SOURCES``).

Raw downloads live in ``data/raw/housing/<dir>`` and are never committed. RWI-GEO-REDX in
particular forbids redistribution of the dataset; only the derived cell and region aggregates
are published.
"""

from __future__ import annotations

import logging
import re
import unicodedata
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import h3
import numpy as np
import pandas as pd
from numpy.typing import NDArray

from haven.paths import PROCESSED_DIR, RAW_DIR
from haven.regions import niva_regions
from haven.sources.http import fetch
from haven.sources.registry import load_sources

log = logging.getLogger(__name__)

HOUSING_DIR: Path = RAW_DIR / "housing"
HOUSING_CELLS_PATH: Path = PROCESSED_DIR / "h3_r4_housing.parquet"
HOUSING_META_PATH: Path = PROCESSED_DIR / "housing_sources.json"
# Growth window: the decade before the latest complete year most sources share.
Y0, Y1 = 2015, 2024
# A Niva unit takes part in a cell only when the matched units hold most of its people.
MIN_CELL_SHARE = 0.5
# RWI growth needs this many listings in the H3 cell in both end years (two public grid cells).
RWI_MIN_LISTINGS = 100.0


@dataclass
class Units:
    """Per-unit growth and level of one source, with how to place the units."""

    source: str
    iso3: str
    y0: int
    y1: int
    level_unit: str
    table: pd.DataFrame  # growth, level, weight + (name1, name2), (lat, lon) or niva
    by: str  # "niva" (match names), "niva_idx" (Niva row given) or "points"


def raw_file(source: str, key: str, dirname: str, filename: str) -> Path:
    """Download (cached) ``files[key]`` of a registry source to data/raw/housing/<dirname>."""
    return fetch(load_sources()[source].files[key], HOUSING_DIR / dirname / filename)


def norm(name: object) -> str:
    """Comparable admin-unit name: ASCII, lower case, generic words and punctuation removed."""
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ").replace("saint ", "st ").replace("st. ", "st ")
    s = re.sub(r"\b(county|parish|borough|city and|city of|city|municipality|district)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", "", s)
    return s


def annual_growth(v0: NDArray[np.floating], v1: NDArray[np.floating], years: int) -> NDArray:
    """Log-annualised growth in % per year."""
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.asarray(100.0 * np.log(v1 / v0) / years, dtype=np.float64)


# ---------------------------------------------------------------------------------------------
# Sources


def rwi_germany() -> Units:
    """RWI-GEO-REDX v17: hedonic asking-price indices on the 1 km INSPIRE grid (houses for sale).

    Grid ids are ``E_N`` in km of EPSG:3035 (lower-left corner); values are €/m². The public
    file only holds grid cells with at least 50 listings in a year, so few grid cells have both
    end years. Growth is therefore taken per H3 cell: the listing-weighted mean log price of all
    its grid cells in each end year, for houses (``HK``) and apartments (``WK``) for sale
    separately, then averaged over the two types by listings. The level is houses only.
    """
    from pyproj import Transformer

    z = raw_file("rwi_geo_redx", "puf_v17", "rwi_redx", "RWI-GEO-REDX_PUF_v17.zip")
    with zipfile.ZipFile(z) as zf, zf.open("RWIGEOREDX_GRIDS_V17_PUF_YEAR_ABS.parquet") as f:
        d = pd.read_parquet(f)
    d = d[d["grid"].str.fullmatch(r"\d+_\d+") & d["housing_type"].isin(["HK", "WK"])]
    en = d["grid"].str.split("_", expand=True).astype(np.int64)
    tr = Transformer.from_crs(3035, 4326, always_xy=True)
    lon, lat = tr.transform(en[0].to_numpy() * 1000 + 500, en[1].to_numpy() * 1000 + 500)
    d = d.assign(cell=[h3.latlng_to_cell(la, lo, 4) for la, lo in zip(lat, lon, strict=True)])
    y0, y1 = Y0, Y1

    def cell_mean(t: str, y: int) -> pd.DataFrame:
        s = d[(d["housing_type"] == t) & np.isfinite(d[f"pindex{y}"])]
        w = s[f"NOBS{y}"].fillna(50.0)
        lp = np.log(s[f"pindex{y}"]) * w
        return pd.DataFrame({"lp": lp.groupby(s["cell"]).sum() / w.groupby(s["cell"]).sum(),
                             "n": w.groupby(s["cell"]).sum()})  # fmt: skip

    parts = []
    for t in ("HK", "WK"):
        m0, m1 = cell_mean(t, y0), cell_mean(t, y1)
        j = m1.join(m0, lsuffix="1", rsuffix="0", how="left")
        parts.append(
            pd.DataFrame(
                {
                    "g": np.where(
                        np.minimum(j["n1"], j["n0"]) >= RWI_MIN_LISTINGS,
                        100.0 * (j["lp1"] - j["lp0"]) / (y1 - y0),
                        np.nan,
                    ),
                    "n": np.minimum(j["n1"], j["n0"]),
                    "level": np.exp(j["lp1"]) if t == "HK" else np.nan,
                    "weight": j["n1"],
                }
            )
        )
    hk, wk = parts
    cells = hk.index.union(wk.index)
    hk, wk = hk.reindex(cells), wk.reindex(cells)
    gn = np.nan_to_num(hk["g"] * hk["n"]) + np.nan_to_num(wk["g"] * wk["n"])
    gd = np.where(np.isfinite(hk["g"]), hk["n"], 0) + np.where(np.isfinite(wk["g"]), wk["n"], 0)
    ll = [h3.cell_to_latlng(c) for c in cells]
    tab = pd.DataFrame(
        {
            "lat": [p[0] for p in ll],
            "lon": [p[1] for p in ll],
            "growth": np.where(gd > 0, gn / np.where(gd > 0, gd, 1), np.nan),
            "level": hk["level"].to_numpy(),
            "weight": np.nan_to_num(hk["weight"].to_numpy()) + np.nan_to_num(wk["weight"]),
        }
    )
    return Units("rwi_geo_redx", "DEU", y0, y1, "€/m² (asking, hedonic)", tab, "points")


US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin",
    "WY": "Wyoming",
}  # fmt: skip


def fhfa_usa() -> Units:
    """FHFA all-transactions house price index by county (annual, developmental)."""
    f = raw_file("fhfa_hpi", "county", "us_fhfa", "hpi_at_county.xlsx")
    d = pd.read_excel(f, header=5)
    d.columns = [str(c).strip() for c in d.columns]
    d = d.rename(columns={"State": "st", "County": "county", "Year": "year", "HPI": "hpi"})
    d["hpi"] = pd.to_numeric(d["hpi"], errors="coerce")
    w = d.pivot_table(index=["st", "county"], columns="year", values="hpi", aggfunc="first")
    t = pd.DataFrame(
        {
            "name1": [US_STATES.get(s, s) for s in w.index.get_level_values(0)],
            "name2": w.index.get_level_values(1),
            "growth": annual_growth(w[Y0].to_numpy(), w[Y1].to_numpy(), Y1 - Y0),
            "level": np.nan,
            "weight": 1.0,
        }
    )
    return Units("fhfa_hpi", "USA", Y0, Y1, "index", t, "niva")


# Local authorities created after the GADM boundaries (2019–2023 reorganisations) → the GADM
# unit that holds most of them.
UK_ALIAS = {
    "Bedford": "Bedfordshire",
    "Bournemouth Christchurch and Poole": "Bournemouth",
    "Cumberland": "Cumbria",
    "Westmorland and Furness": "Cumbria",
    "Isle of Anglesey": "Anglesey",
    "North Northamptonshire": "Northamptonshire",
    "West Northamptonshire": "Northamptonshire",
    "The Vale of Glamorgan": "Vale of Glamorgan",
    "London": "Greater London",
}
# Local authorities (England, Wales, Scotland, Northern Ireland), English counties and London.
UK_CODES = ("E06", "E07", "E08", "E09", "E10", "W06", "S12", "N09")


def uk_hpi_gbr() -> Units:
    """UK House Price Index (HM Land Registry, ONS, RoS, LPS): mix-adjusted average price.

    Annual means of the monthly average price per local authority and English county; units
    are placed on GADM level 2 by name (several authorities can fall in one GADM county, whose
    value is then their sales-weighted mean).
    """
    f = raw_file("uk_hpi", "full_2026_09", "uk_hpi", "UK-HPI-full-file-2026-09.csv")
    d = pd.read_csv(f, usecols=["Date", "RegionName", "AreaCode", "AveragePrice", "SalesVolume"])
    d = d[d["AreaCode"].str[:3].isin(UK_CODES) | (d["RegionName"] == "London")]
    d = d.assign(year=d["Date"].str[-4:].astype(int))
    a = (
        d.groupby(["RegionName", "year"])
        .agg(price=("AveragePrice", "mean"), sales=("SalesVolume", "sum"))
        .reset_index()
    )
    w = a.pivot_table(index="RegionName", columns="year", values="price")
    sales = a.pivot_table(index="RegionName", columns="year", values="sales")
    # London as a whole only where no borough matched (GADM has one Greater London unit).
    t = pd.DataFrame(
        {
            "name2": [UK_ALIAS.get(n, n) for n in w.index],
            "growth": annual_growth(w[Y0].to_numpy(), w[Y1].to_numpy(), Y1 - Y0),
            "level": w[Y1].to_numpy(),
            "weight": np.nan_to_num(sales[Y1].to_numpy(), nan=1.0) + 1.0,
        }
    )
    return Units("uk_hpi", "GBR", Y0, Y1, "£ average price (mix-adjusted)", t, "niva")


def scb_sweden() -> Units:
    """Statistics Sweden: average purchase price of one- and two-dwelling homes by kommun."""
    f = raw_file("scb_fastpris", "kommun_2000_2025", "se_scb", "FastprisSHRegionAr_2000-2025.csv")
    d = pd.read_csv(f, encoding="latin-1")
    d = d[d["type of real estate"].str.startswith("permanent dwelling")]
    d = d[d["region"].str.match(r"^\d{4} ")]
    col = "Purchase price, average in 1 000 SEK {}"
    v0 = pd.to_numeric(d[col.format(Y0)], errors="coerce").to_numpy(dtype=np.float64)
    v1 = pd.to_numeric(d[col.format(Y1)], errors="coerce").to_numpy(dtype=np.float64)
    n1 = pd.to_numeric(d[f"Number {Y1}"], errors="coerce").fillna(1.0).to_numpy()
    t = pd.DataFrame(
        {
            "name2": d["region"].str[5:].to_numpy(),
            "growth": annual_growth(v0, v1, Y1 - Y0),
            "level": v1 * 1000.0,
            "weight": n1,
        }
    )
    return Units("scb_fastpris", "SWE", Y0, Y1, "SEK average purchase price", t, "niva")


def mlit_japan() -> Units:
    """MLIT official land prices (Chika Koji), residential points, with their price history.

    The 2026 file carries each point's history (``L01_062`` = 1983 … ``L01_105`` = 2026; 0 =
    not surveyed). Growth is per point between ``Y0`` and ``Y1``; levels are yen per m² of land.
    """
    import pyogrio

    z = raw_file("mlit_land_price", "l01_2026", "jp_mlit", "L01-26_GML.zip")
    d = pyogrio.read_dataframe(f"/vsizip/{z}/L01-26_GML/L01-26.shp", encoding="cp932")
    d = d[d["L01_002"] == "000"]  # residential land
    col = lambda y: f"L01_{62 + y - 1983:03d}"  # noqa: E731
    v0 = pd.to_numeric(d[col(Y0)], errors="coerce").replace(0, np.nan).to_numpy(dtype=float)
    v1 = pd.to_numeric(d[col(Y1)], errors="coerce").replace(0, np.nan).to_numpy(dtype=float)
    t = pd.DataFrame(
        {
            "lat": d.geometry.y.to_numpy(),
            "lon": d.geometry.x.to_numpy(),
            "growth": annual_growth(v0, v1, Y1 - Y0),
            "level": v1,
            "weight": 1.0,
        }
    )
    return Units("mlit_land_price", "JPN", Y0, Y1, "¥/m² residential land", t, "points")


OECD_FILTER = {"FREQ": "A", "UNIT_MEASURE": "IX", "ADJUSTMENT": "N"}
# Preference order within one OECD area when several series exist.
OECD_PREF = {
    "MEASURE": ["RHPI", "OHPI"],
    "VINTAGE": ["_T", "EXISTING", "NEW"],
    "DWELLINGS": ["_T", "SINGLE_F", "MULTI_F"],
}
# Countries taken from a finer national source instead.
OECD_SKIP = {"DEU", "GBR", "JPN", "SWE", "USA"}


def _oecd_series() -> pd.DataFrame:
    """Annual regional index series (one per OECD area), cached as a small parquet."""
    cache = HOUSING_DIR / "oecd_rhpi" / "rhpi_regional_annual.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    f = raw_file("oecd_rhpi", "all", "oecd_rhpi", "RHPI_ALL_all_labels.csv")
    cols = ["REF_AREA_TYPE", "REF_AREA", "TIME_PERIOD", "OBS_VALUE", *OECD_FILTER, *OECD_PREF]
    d = pd.read_csv(f, usecols=cols, dtype=str)
    d = d[d["REF_AREA_TYPE"].isin(["REG_BIG", "REG_SMALL"])]
    for k, v in OECD_FILTER.items():
        d = d[d[k] == v]
    rank = sum(
        d[k].map({c: i for i, c in enumerate(order)}).fillna(9) * 10**j
        for j, (k, order) in enumerate(reversed(OECD_PREF.items()))
    )
    d = d.assign(rank=rank, year=d["TIME_PERIOD"].astype(int), value=d["OBS_VALUE"].astype(float))
    best = d.groupby("REF_AREA")["rank"].transform("min")
    d = d[d["rank"] == best][["REF_AREA", "year", "value"]]
    cache.parent.mkdir(parents=True, exist_ok=True)
    d.to_parquet(cache, index=False)
    return d


def oecd_regions() -> list[Units]:
    """OECD regional house price indices (TL2/TL3), mapped to Niva units by config table.

    Within a country the series with the fewest units is placed first, so a prefecture or a
    département overrides the macro-region that contains it. The end year is the latest year
    all of the country's series reach (at most ``Y1``).
    """
    import yaml

    from haven.paths import CONFIG_DIR

    areas = yaml.safe_load((CONFIG_DIR / "housing_oecd_regions.yaml").read_text())["areas"]
    d = _oecd_series()
    wide = d.pivot_table(index="REF_AREA", columns="year", values="value")
    niva = niva_regions_units()
    out = []
    for iso in sorted({a[0] for a in areas.values()} - OECD_SKIP):
        n = niva[niva["iso3"] == iso]
        col = {1: "NAME_1", 2: "NAME_2"}
        rows = []
        for code, (_, level, names) in areas.items():
            if areas[code][0] != iso or code not in wide.index:
                continue
            want = {norm(x) for x in names}
            idx = n.index[[norm(v) in want for v in n[col[level]]]]
            missing = want - {norm(v) for v in n.loc[idx, col[level]]}
            if missing:
                log.warning("oecd %s: no Niva unit named %s", code, sorted(missing))
            rows.append((code, list(idx)))
        if not rows:
            continue
        codes = [c for c, _ in rows]
        last = wide.loc[codes].apply(lambda r: r.last_valid_index(), axis=1)
        y1 = int(min(Y1, last.min()))
        y0 = Y0
        taken: set[int] = set()
        recs = []
        for code, idx in sorted(rows, key=lambda r: len(r[1])):
            g = float(annual_growth(np.array([wide.loc[code, y0]]), np.array([wide.loc[code, y1]]),
                                    y1 - y0)[0])  # fmt: skip
            for i in idx:
                if i not in taken and np.isfinite(g):
                    taken.add(i)
                    recs.append({"niva": i, "growth": g, "level": np.nan, "weight": 1.0})
        if recs:
            out.append(Units("oecd_rhpi", iso, y0, y1, "index", pd.DataFrame(recs), "niva_idx"))
    return out


def niva_regions_units() -> pd.DataFrame:
    """Niva unit attributes (names, ISO3), without geometry."""
    from haven.regions import niva_units

    return pd.DataFrame(niva_units().drop(columns="geometry"))


SOURCES: list[Callable[[], Units | list[Units]]] = [
    rwi_germany,
    uk_hpi_gbr,
    fhfa_usa,
    scb_sweden,
    mlit_japan,
    oecd_regions,
]


# ---------------------------------------------------------------------------------------------
# Placement on cells


def place_on_niva(u: Units, niva: pd.DataFrame) -> pd.Series:
    """Niva unit index for each row of ``u.table`` (-1 when no match).

    Match on (admin-1, admin-2) names within the country; then admin-2 alone where unique;
    then an alternative name column (``alt2``) the same way.
    """
    n = niva[niva["iso3"] == u.iso3]
    k12 = {(norm(a), norm(b)): i for i, a, b in zip(n.index, n["NAME_1"], n["NAME_2"], strict=True)}
    c2 = pd.Series([norm(b) for b in n["NAME_2"]]).value_counts()
    k2 = {norm(b): i for i, b in zip(n.index, n["NAME_2"], strict=True) if c2[norm(b)] == 1}
    out = []
    t = u.table
    for i in range(len(t)):
        a = norm(t["name1"].to_numpy()[i]) if "name1" in t else "\0"
        hit = -1
        for col in ("name2", "alt2"):
            if col not in t or hit >= 0:
                continue
            b = norm(t[col].to_numpy()[i])
            hit = k12.get((a, b), k2.get(b, -1))
        out.append(hit)
    s = pd.Series(out, index=t.index, dtype=np.int64)
    log.info("%s: %d of %d units matched to Niva units", u.source, int((s >= 0).sum()), len(s))
    return s


def to_cells(u: Units, base: pd.DataFrame, niva_cache: dict[str, object]) -> pd.DataFrame:
    """Cell growth and level of one source (NaN where the source does not reach)."""
    ncell = len(base)
    out = {}
    if u.by == "points":
        pos = {c: i for i, c in enumerate(base["h3"].to_numpy())}
        cell = np.array(
            [
                pos.get(h3.latlng_to_cell(la, lo, 4), -1)
                for la, lo in zip(u.table["lat"], u.table["lon"], strict=True)
            ]
        )
        for col in ("growth", "level"):
            v = u.table[col].to_numpy(dtype=np.float64)
            w = u.table["weight"].to_numpy(dtype=np.float64)
            ok = (cell >= 0) & np.isfinite(v)
            num = np.bincount(cell[ok], weights=(w * v)[ok], minlength=ncell)
            den = np.bincount(cell[ok], weights=w[ok], minlength=ncell)
            with np.errstate(invalid="ignore", divide="ignore"):
                out[col] = np.where(den > 0, num / den, np.nan)
    else:
        if "niva" not in niva_cache:
            niva_cache["niva"] = niva_regions(base)
        niva = niva_cache["niva"]
        if u.by == "niva_idx":
            idx = u.table["niva"].astype(np.int64)
        else:
            idx = place_on_niva(u, niva.units)  # type: ignore[attr-defined]
        share = niva.share  # type: ignore[attr-defined]
        nn = share.shape[1]
        for col in ("growth", "level"):
            v = u.table[col].to_numpy(dtype=np.float64)
            w = u.table["weight"].to_numpy(dtype=np.float64)
            ok = (idx.to_numpy() >= 0) & np.isfinite(v)
            # Several source units can fall in one Niva unit: weighted mean.
            num = np.bincount(idx[ok], weights=(w * v)[ok], minlength=nn)
            den = np.bincount(idx[ok], weights=w[ok], minlength=nn)
            has = den > 0
            uv = np.where(has, num / np.where(has, den, 1.0), 0.0)
            cnum = share @ uv
            cden = share @ has.astype(np.float64)
            with np.errstate(invalid="ignore", divide="ignore"):
                out[col] = np.where(cden > MIN_CELL_SHARE, cnum / cden, np.nan)
    return pd.DataFrame(out)


def _relative(df: pd.DataFrame, base: pd.DataFrame) -> pd.DataFrame:
    """Growth and level relative to the national population-weighted mean of the same source.

    "National" is the source's country (``df["iso3"]``), not the grid country of the cell, so
    a border cell filled from a neighbour's data is compared with that neighbour.
    """
    pop = np.nan_to_num(base["population"].to_numpy(dtype=np.float64)) + 1e-9
    df = df.copy()
    df["rel_growth"] = np.nan
    df["rel_level"] = np.nan
    key = df["iso3"].fillna("").astype(str) + "|" + df["source"].fillna("")
    for k, grp in df.groupby(key).groups.items():
        if str(k).endswith("|"):
            continue
        ix = np.asarray(grp)
        for col, rel in (("growth", "rel_growth"), ("level", "rel_level")):
            v = df.loc[ix, col].to_numpy(dtype=np.float64)
            ok = np.isfinite(v)
            if ok.sum() < 2:
                continue
            m = np.average(v[ok], weights=pop[ix][ok])
            df.loc[ix, rel] = v - m if rel == "rel_growth" else v / m
    return df


def build_housing(base: pd.DataFrame) -> pd.DataFrame:
    """Housing fields on the baseline cells (written to ``h3_r4_housing.parquet``)."""
    cells = pd.DataFrame(
        {
            "h3": base["h3"].to_numpy(),
            "growth": np.nan,
            "level": np.nan,
            "source": None,
            "iso3": None,
            "unit": -1,
        }
    )
    cache: dict[str, object] = {}
    pop = np.nan_to_num(base["population"].to_numpy(dtype=np.float64))
    units: list[Units] = []
    for make in SOURCES:
        r = make()
        units.extend(r if isinstance(r, list) else [r])
    meta = []
    for k, u in enumerate(units):
        meta.append(
            {"source": u.source, "iso3": u.iso3, "y0": u.y0, "y1": u.y1, "level_unit": u.level_unit}
        )
        c = to_cells(u, base, cache)
        free = cells["source"].isna().to_numpy() & (
            np.isfinite(c["growth"]).to_numpy() | np.isfinite(c["level"]).to_numpy()
        )
        cells.loc[free, ["growth", "level"]] = c.loc[free, ["growth", "level"]].to_numpy()
        cells.loc[free, "source"] = u.source
        cells.loc[free, "iso3"] = u.iso3
        cells.loc[free, "unit"] = k
        g = c["growth"].to_numpy()
        fin = free & np.isfinite(g)
        log.info(
            "%s (%s %d–%d): %d cells, %.1f M people; population-weighted growth %.2f %%/yr",
            u.source,
            u.iso3,
            u.y0,
            u.y1,
            int(free.sum()),
            pop[free].sum() / 1e6,
            np.average(g[fin], weights=pop[fin] + 1e-9) if fin.any() else np.nan,
        )
    cells = _relative(cells, base)
    HOUSING_CELLS_PATH.parent.mkdir(parents=True, exist_ok=True)
    cells.to_parquet(HOUSING_CELLS_PATH, index=False)
    import json

    HOUSING_META_PATH.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    return cells
