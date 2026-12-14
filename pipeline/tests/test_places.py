"""Cell place labels: the largest city inside a cell wins over a nearer, smaller neighbour."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import geopandas as gpd
import h3
import pandas as pd
import pytest
from shapely.geometry import Point

from haven.indicators import admin


def test_largest_place_inside_cell_labels_it(monkeypatch: pytest.MonkeyPatch) -> None:
    cell = h3.latlng_to_cell(28.61, 77.21, 4)
    lat, lon = h3.cell_to_latlng(cell)
    other = h3.latlng_to_cell(40.0, 0.0, 4)
    olat, olon = h3.cell_to_latlng(other)
    # "Big" sits inside the cell near a corner; "Near" lies just past an edge midpoint, so it is
    # closer to the centre but in a neighbouring cell; "Lone" is near a cell with no place inside.
    v = h3.cell_to_boundary(cell)
    big = (lat + 0.93 * (v[0][0] - lat), lon + 0.93 * (v[0][1] - lon))
    mid = ((v[2][0] + v[3][0]) / 2, (v[2][1] + v[3][1]) / 2)
    near = (lat + 1.06 * (mid[0] - lat), lon + 1.06 * (mid[1] - lon))
    places = gpd.GeoDataFrame(
        {
            "NAME": ["Big", "Near", "Lone"],
            "ADM0NAME": ["A", "A", "B"],
            "POP_MAX": [15e6, 1e6, 5e4],
            "geometry": [Point(big[1], big[0]), Point(near[1], near[0]), Point(olon + 0.6, olat)],
        },
        crs="EPSG:4326",
    )
    assert h3.latlng_to_cell(*big, 4) == cell
    assert h3.latlng_to_cell(*near, 4) != cell
    proj = places.to_crs("EPSG:6933").geometry
    centre = gpd.GeoSeries([Point(lon, lat)], crs="EPSG:4326").to_crs("EPSG:6933")[0]
    assert proj[1].distance(centre) < proj[0].distance(centre)

    def fake_read(path: Any, *a: Any, **k: Any) -> gpd.GeoDataFrame:
        return places

    monkeypatch.setattr(admin, "natural_earth", lambda key: Path("places.shp"))
    monkeypatch.setattr(admin.gpd, "read_file", fake_read)
    cells = pd.DataFrame({"h3": [cell, other], "lat": [lat, olat], "lon": [lon, olon]})
    out = admin.nearest_places(cells).set_index("h3")
    assert out.loc[cell, "place"] == "Big"
    assert out.loc[other, "place"] == "Lone"
