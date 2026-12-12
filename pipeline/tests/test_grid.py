"""H3 geometry (antimeridian, poles), habitability mask and area-weighted aggregation."""

from __future__ import annotations

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import pytest
from pyproj import Geod
from shapely.geometry import MultiPolygon, Polygon

from haven.grid.build import MaskConfig, habitability
from haven.grid.h3grid import cell_polygon, cells_to_geodataframe, crosses_antimeridian
from haven.grid.weights import RegularGrid, aggregate_mean, aggregate_sum, build_weights

GEOD = Geod(ellps="WGS84")


def _geodesic_area_km2(geom: Polygon | MultiPolygon) -> float:
    return abs(GEOD.geometry_area_perimeter(geom)[0]) / 1e6


def test_regular_cell_polygon_matches_h3_area() -> None:
    cell = h3.latlng_to_cell(48.1, 11.6, 4)  # Munich
    poly = cell_polygon(cell)
    assert isinstance(poly, Polygon) and poly.is_valid
    assert _geodesic_area_km2(poly) == pytest.approx(h3.cell_area(cell, "km^2"), rel=0.01)


def test_antimeridian_cell_is_split_not_wrapped() -> None:
    cell = h3.latlng_to_cell(-17.0, 179.99, 4)  # Fiji, straddles ±180°
    lngs = [p[1] for p in h3.cell_to_boundary(cell)]
    assert crosses_antimeridian(lngs)
    geom = cell_polygon(cell)
    assert isinstance(geom, MultiPolygon) and geom.is_valid
    minx, _, maxx, _ = geom.bounds
    assert minx >= -180.0 and maxx <= 180.0
    # A naive polygon would span ~360° of longitude; the split one keeps the true area.
    assert _geodesic_area_km2(geom) == pytest.approx(h3.cell_area(cell, "km^2"), rel=0.01)


def test_pole_cell_is_a_cap() -> None:
    cell = h3.latlng_to_cell(90.0, 0.0, 4)
    geom = cell_polygon(cell)
    assert geom.bounds[3] == 90.0 and geom.is_valid


def test_habitability_rules() -> None:
    df = pd.DataFrame(
        {
            "lat": [50.0, 50.0, 70.0, 30.0, -70.0],
            "land_frac": [0.9, 0.05, 1.0, 1.0, 1.0],
            "ice_frac": [0.0, 0.0, 0.9, 0.0, 0.0],
            "elev_mean_m": [200.0, 0.0, 1000.0, 4500.0, np.nan],
        }
    )
    mask = MaskConfig(min_land_frac=0.1, max_ice_frac=0.5, max_elevation_m=4000, min_lat=-60)
    out = habitability(df, mask)
    assert out["habitable"].tolist() == [True, False, False, False, False]
    assert out["mask_reason"].tolist()[1:] == [
        "little_land",
        "ice",
        "high_elevation",
        "south_of_coverage",
    ]


@pytest.fixture(scope="module")
def small_case() -> tuple[RegularGrid, gpd.GeoDataFrame]:
    grid = RegularGrid(west=10.0, south=45.0, east=14.0, north=49.0, nx=16, ny=16)  # 0.25°
    cells = [h3.latlng_to_cell(47.0, 12.0, 4), h3.latlng_to_cell(46.2, 13.1, 4)]
    return grid, cells_to_geodataframe(cells)


def test_weights_sum_to_cell_area(small_case: tuple[RegularGrid, gpd.GeoDataFrame]) -> None:
    grid, cells = small_case
    w = build_weights(grid, cells)
    total = np.asarray(w.sum(axis=1)).ravel()
    np.testing.assert_allclose(total, cells["area_km2"], rtol=0.02)


def test_aggregate_mean_constant_and_gradient(
    small_case: tuple[RegularGrid, gpd.GeoDataFrame],
) -> None:
    grid, cells = small_case
    w = build_weights(grid, cells)
    np.testing.assert_allclose(aggregate_mean(w, np.full((16, 16), 7.0)), 7.0)
    # A field equal to latitude must aggregate to (approximately) the cell-centre latitude.
    lat_field = np.repeat(grid.row_lats()[:, None], 16, axis=1)
    np.testing.assert_allclose(aggregate_mean(w, lat_field), cells["lat"], atol=0.05)


def test_aggregate_mean_ignores_nan(small_case: tuple[RegularGrid, gpd.GeoDataFrame]) -> None:
    grid, cells = small_case
    w = build_weights(grid, cells)
    field = np.full((16, 16), 3.0)
    field[:, :8] = np.nan  # western half missing
    out = aggregate_mean(w, field)
    assert np.all(np.isclose(out, 3.0) | np.isnan(out))
    assert np.isnan(aggregate_mean(w, np.full((16, 16), np.nan))).all()


def test_aggregate_sum_conserves_totals(small_case: tuple[RegularGrid, gpd.GeoDataFrame]) -> None:
    grid, cells = small_case
    w = build_weights(grid, cells)
    density = 10.0  # people per km²
    people = np.repeat(grid.cell_area_km2()[:, None], 16, axis=1) * density
    np.testing.assert_allclose(
        aggregate_sum(w, people, grid), cells["area_km2"] * density, rtol=0.02
    )
