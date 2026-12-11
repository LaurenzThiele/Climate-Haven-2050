"""Source-specific transforms: rasterisation, water-stress score, coastal exposure, nearest fill."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from haven.ensemble.nex_h3 import NEX_GRID, nearest_fill, to_north_up
from haven.grid.weights import RegularGrid
from haven.indicators.aqueduct import ARID_LABEL, basin_scores, water_stress_score
from haven.indicators.coastal import BIN_EDGES, share_below
from haven.indicators.hexagg import ids_to_values, rasterize_ids


def test_rasterize_ids_places_polygons_correctly() -> None:
    grid = RegularGrid(west=0.0, south=0.0, east=10.0, north=10.0, nx=10, ny=10)
    gdf = gpd.GeoDataFrame(geometry=[box(0, 0, 2, 2), box(7, 8, 10, 10)], crs=4326)
    ids = rasterize_ids(gdf, grid)
    assert ids[9, 0] == 0 and ids[8, 1] == 0  # south-west corner (row 9 = southernmost)
    assert ids[0, 9] == 1 and ids[1, 7] == 1  # north-east corner
    assert ids[5, 5] == -1
    vals = ids_to_values(ids, np.array([10.0, 20.0]))
    assert vals[9, 0] == 10.0 and vals[0, 9] == 20.0 and np.isnan(vals[5, 5])


def test_water_stress_score_thresholds() -> None:
    r = np.array([0.0, 0.1, 0.2, 0.4, 0.8, 5.0])
    np.testing.assert_allclose(water_stress_score(r), [0.0, 1.0, 2.0, 3.0, 4.0, 5.0])


def test_basin_scores_baseline_and_arid() -> None:
    df = pd.DataFrame(
        {
            "ws4024tr": [0.4, 0.05, 0.3],
            "ws4024cr": [2.0, 0.0, 1.0],
            "ws4024tl": ["High", "Low", ARID_LABEL],
            "ws4028tr": [0.8, 0.05, 0.3],
            "ws4028cr": [4.0, 0.0, 1.0],
            "ws4028tl": ["High", "Low", ARID_LABEL],
        }
    )
    s = basin_scores(df)
    assert s.loc[0, "baseline"] == pytest.approx(2.0)  # 0.4 / 2 = 0.2 -> score 2
    assert s.loc[0, "ssp585"] == pytest.approx(4.0)
    assert s.loc[1, "baseline"] == s.loc[1, "ssp245"]  # undefined change -> no change
    assert (s.loc[2] == 5.0).all()  # arid and low water use


def test_share_below_interpolates_and_bounds() -> None:
    hist = np.zeros((1, len(BIN_EDGES)))
    i0 = int(np.searchsorted(BIN_EDGES, 0.0))
    hist[0, i0] = 10.0  # 10 km² between 0.0 and 0.1 m
    hist[0, -1] = 90.0  # 90 km² high ground
    area = np.array([100.0])
    assert share_below(hist, area, -1.0)[0] == pytest.approx(0.0)
    assert share_below(hist, area, 0.05)[0] == pytest.approx(0.05)
    assert share_below(hist, area, 3.0)[0] == pytest.approx(0.10)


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
