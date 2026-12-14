"""Country and first-level region attribution, nearest city labels, and a country-level
adaptive-capacity proxy.

Cells are attributed by their centroid (point-in-polygon against Natural Earth 1:10m admin-0 and
admin-1). Coastal cells whose centroid falls in the sea get the nearest polygon. Because a
resolution-4 cell spans ~40 km, border cells inherit a single country: country-level indicators
therefore create artificial edges at borders (documented limitation).

Adaptive capacity: the ND-GAIN readiness index (gain.nd.edu) and the World Bank API are blocked in
the build environment. As a transparent proxy we use log GDP per capita from the Natural Earth
admin-0 attributes (``GDP_MD`` / ``POP_EST``, World Bank 2019 vintage). ND-GAIN readiness and GDP
per capita are strongly correlated across countries, but the proxy ignores governance and social
readiness; it only enters the optional modifier.
"""

from __future__ import annotations

import logging

import geopandas as gpd
import numpy as np
import pandas as pd

from haven.sources.registry import natural_earth

log = logging.getLogger(__name__)


def _attribute(points: gpd.GeoDataFrame, polys: gpd.GeoDataFrame, cols: list[str]) -> pd.DataFrame:
    joined = gpd.sjoin(points, polys[[*cols, "geometry"]], how="left", predicate="within")
    joined = joined[~joined.index.duplicated(keep="first")]
    missing = joined[cols[0]].isna()
    if missing.any():
        pts_eq = points.loc[missing].to_crs("EPSG:6933")
        near = gpd.sjoin_nearest(pts_eq, polys[[*cols, "geometry"]].to_crs("EPSG:6933"), how="left")
        near = near[~near.index.duplicated(keep="first")]
        joined.loc[missing, cols] = near[cols].to_numpy()
    return joined[cols]


def admin_attributes(cells: pd.DataFrame) -> pd.DataFrame:
    """Country (ISO3, name), admin-1 region, and GDP-per-capita proxy for each cell centroid."""
    pts = gpd.GeoDataFrame(
        {"h3": cells["h3"].to_numpy()},
        geometry=gpd.points_from_xy(cells["lon"], cells["lat"]),
        crs="EPSG:4326",
    )
    countries = gpd.read_file(natural_earth("countries"))
    # ISO_A3 is -99 for a few countries (e.g. France, Norway); ADM0_A3 is always populated.
    countries["iso3"] = countries["ADM0_A3"]
    countries["gdp_pc_usd"] = countries["GDP_MD"] * 1e6 / countries["POP_EST"].replace(0, np.nan)
    countries = countries.rename(columns={"NAME": "country", "INCOME_GRP": "income_group"})
    c = _attribute(pts, countries, ["iso3", "country", "gdp_pc_usd", "income_group"])
    admin1 = gpd.read_file(natural_earth("admin1"))
    # Natural Earth admin-1 already has a (sub-national grouping) "region" column; drop it so
    # the admin-1 name can take that name.
    admin1 = admin1.drop(columns=["region"], errors="ignore").rename(
        columns={"name": "region", "adm1_code": "region_code"}
    )
    r = _attribute(pts, admin1, ["region_code", "region"])
    out = pd.concat([pts[["h3"]], c, r], axis=1)
    out["gdp_pc_usd"] = pd.to_numeric(out["gdp_pc_usd"], errors="coerce")
    return out


def country_population() -> pd.Series:
    """Natural Earth population estimate (``POP_EST``, ~2019) by ISO3 (``ADM0_A3``)."""
    countries = gpd.read_file(natural_earth("countries"), columns=["ADM0_A3", "POP_EST"])
    return countries.groupby("ADM0_A3")["POP_EST"].sum().astype(float)


def nearest_places(cells: pd.DataFrame, max_km: float = 150.0) -> pd.DataFrame:
    """Natural Earth populated place (name, country, population) that labels each cell.

    A cell takes the most populous place inside it; cells without one take the nearest place
    within ``max_km``. Nearest-only labelling let a smaller neighbour (Faridabad) name the cell
    that contains a much larger city (Delhi), so that city could not be found at all.
    """
    import h3

    places = gpd.read_file(natural_earth("places"))[["NAME", "ADM0NAME", "POP_MAX", "geometry"]]
    places = places.rename(
        columns={"NAME": "place", "ADM0NAME": "place_country", "POP_MAX": "place_pop"}
    )
    pts = gpd.GeoDataFrame(
        {"h3": cells["h3"].to_numpy()},
        geometry=gpd.points_from_xy(cells["lon"], cells["lat"]),
        crs="EPSG:4326",
    ).to_crs("EPSG:6933")
    near = gpd.sjoin_nearest(
        pts, places.to_crs("EPSG:6933"), how="left", distance_col="place_dist_m"
    )
    near = near[~near.index.duplicated(keep="first")]
    near.loc[near["place_dist_m"] > max_km * 1000, ["place", "place_country", "place_pop"]] = None
    near = pd.DataFrame(near[["h3", "place", "place_country", "place_pop", "place_dist_m"]])

    res = h3.get_resolution(str(cells["h3"].iloc[0]))
    inside = places.assign(
        h3=[h3.latlng_to_cell(g.y, g.x, res) for g in places.geometry],
    ).sort_values("place_pop", ascending=False)
    inside = inside[~inside["h3"].duplicated(keep="first")].set_index("h3")
    own = near["h3"].isin(inside.index)
    hit = inside.loc[near.loc[own, "h3"]]
    centres = pts.set_index("h3").loc[near.loc[own, "h3"]].geometry
    near.loc[own, "place"] = hit["place"].to_numpy()
    near.loc[own, "place_country"] = hit["place_country"].to_numpy()
    near.loc[own, "place_pop"] = hit["place_pop"].to_numpy()
    near.loc[own, "place_dist_m"] = centres.distance(
        gpd.GeoSeries(hit.geometry.to_numpy(), crs="EPSG:4326").to_crs("EPSG:6933"), align=False
    ).to_numpy()
    return pd.DataFrame(near[["h3", "place", "place_country", "place_pop", "place_dist_m"]])
