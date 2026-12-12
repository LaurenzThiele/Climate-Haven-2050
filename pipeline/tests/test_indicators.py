"""Source-specific transforms: rasterisation, water-stress score, coastal exposure, nearest fill."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from haven.ensemble.nex_h3 import NEX_GRID, nearest_fill, to_north_up
from haven.grid.weights import RegularGrid
from haven.indicators.aqueduct import basin_scores
from haven.indicators.coastal import BIN_EDGES, nearest_values, share_below
from haven.indicators.hexagg import ids_to_values, rasterize_ids
from haven.scenarios import gwl_weight, interpolate_by_warming


def test_rasterize_ids_places_polygons_correctly() -> None:
    grid = RegularGrid(west=0.0, south=0.0, east=10.0, north=10.0, nx=10, ny=10)
    gdf = gpd.GeoDataFrame(geometry=[box(0, 0, 2, 2), box(7, 8, 10, 10)], crs=4326)
    ids = rasterize_ids(gdf, grid)
    assert ids[9, 0] == 0 and ids[8, 1] == 0  # south-west corner (row 9 = southernmost)
    assert ids[0, 9] == 1 and ids[1, 7] == 1  # north-east corner
    assert ids[5, 5] == -1
    vals = ids_to_values(ids, np.array([10.0, 20.0]))
    assert vals[9, 0] == 10.0 and vals[0, 9] == 20.0 and np.isnan(vals[5, 5])


def test_basin_scores_maps_scenarios_and_interpolates() -> None:
    baseline = pd.DataFrame({"pfaf_id": [1, 1, 2, 3], "bws_score": [2.0, 2.0, 5.0, -9999.0]})
    future = pd.DataFrame(
        {
            "pfaf_id": [1, 2, 3],
            "opt50_ws_x_s": [2.0, 5.0, 1.0],
            "bau50_ws_x_s": [3.0, 5.0, 1.0],
            "pes50_ws_x_s": [4.0, 5.0, -9999.0],
        }
    )
    s = basin_scores(baseline, future)
    assert s.loc[1, "baseline"] == 2.0 and s.loc[1, "ssp370"] == 3.0 and s.loc[1, "ssp585"] == 4.0
    # SSP2-4.5 lies 75 % of the way from SSP1-2.6 (1.7 °C) to SSP3-7.0 (2.1 °C).
    assert s.loc[1, "ssp245"] == pytest.approx(2.75)
    assert (s.loc[2] == 5.0).all()  # arid and low water use stays at the maximum
    assert np.isnan(s.loc[3, "baseline"]) and np.isnan(s.loc[3, "ssp585"])


def test_gwl_weight_matches_ar6_best_estimates() -> None:
    assert gwl_weight("ssp245", "ssp126", "ssp370") == pytest.approx(0.75)
    np.testing.assert_allclose(interpolate_by_warming([0.0], [4.0]), [3.0])


def test_share_below_interpolates_and_bounds() -> None:
    hist = np.zeros((1, len(BIN_EDGES)))
    i0 = int(np.searchsorted(BIN_EDGES, 0.0))
    hist[0, i0] = 10.0  # 10 km² between 0.0 and 0.1 m
    hist[0, -1] = 90.0  # 90 km² high ground
    area = np.array([100.0])
    assert share_below(hist, area, -1.0)[0] == pytest.approx(0.0)
    assert share_below(hist, area, 0.05)[0] == pytest.approx(0.05)
    assert share_below(hist, area, 3.0)[0] == pytest.approx(0.10)
    # Per-cell levels broadcast over the histogram rows.
    two = np.vstack([hist, hist])
    np.testing.assert_allclose(
        share_below(two, np.r_[area, area], np.array([0.05, 3.0])), [0.05, 0.1]
    )


def test_nearest_values_skips_missing_and_far_points() -> None:
    src_lat = np.array([0.0, 0.0, 10.0])
    src_lon = np.array([0.0, 1.0, 0.0])
    vals = np.array([[np.nan, 1.0], [2.0, 3.0], [4.0, 5.0]])
    out = nearest_values(
        np.array([0.0, 9.0, 30.0]), np.array([0.1, 0.0, 0.0]), src_lat, src_lon, vals
    )
    np.testing.assert_allclose(out[0], [2.0, 3.0])  # nearest point has a NaN -> next finite one
    np.testing.assert_allclose(out[1], [4.0, 5.0])
    assert np.isnan(out[2]).all()  # > 400 km from any source point


def test_to_north_up_orientation() -> None:
    field = np.zeros((NEX_GRID.ny, NEX_GRID.nx))
    field[0, 0] = 1.0  # southernmost row, lon 0.125° E
    out = to_north_up(field)
    assert out[-1, NEX_GRID.nx // 2] == 1.0  # last row (south), column at lon 0.125°


def test_nearest_fill_respects_distance() -> None:
    lat = np.array([0.0, 0.0, 0.0])
    lon = np.array([0.0, 0.5, 5.0])  # 0.5° ≈ 56 km; 5° ≈ 556 km
    out = nearest_fill(np.array([1.0, np.nan, np.nan]), lat, lon, max_km=100.0)
    assert out[1] == 1.0 and np.isnan(out[2])
