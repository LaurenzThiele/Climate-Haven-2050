"""Publication-quality global hexagon maps (matplotlib, Equal Earth projection)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import PolyCollection
from matplotlib.colors import BoundaryNorm, Colormap, Normalize, TwoSlopeNorm
from numpy.typing import NDArray
from pyproj import Transformer
from shapely.geometry import MultiPolygon, Polygon

from haven.grid.h3grid import cell_polygon
from haven.sources.registry import natural_earth

EQUAL_EARTH = "EPSG:8857"
_TF = Transformer.from_crs("EPSG:4326", EQUAL_EARTH, always_xy=True)
INK = "#1f2933"
MUTED = "#6b7785"


@lru_cache(maxsize=4)
def _projected_polys(cells: tuple[str, ...]) -> tuple[list[NDArray[np.float64]], NDArray[np.int64]]:
    verts: list[NDArray[np.float64]] = []
    owner: list[int] = []
    for i, c in enumerate(cells):
        geom = cell_polygon(c)
        parts = geom.geoms if isinstance(geom, MultiPolygon) else [geom]
        for p in parts:
            assert isinstance(p, Polygon)
            x, y = p.exterior.coords.xy
            px, py = _TF.transform(np.asarray(x), np.asarray(y))
            verts.append(np.column_stack([px, py]))
            owner.append(i)
    return verts, np.asarray(owner)


@lru_cache(maxsize=1)
def _land_outline() -> list[NDArray[np.float64]]:
    land = gpd.read_file(natural_earth("countries_110m")).to_crs(EQUAL_EARTH)
    rings: list[NDArray[np.float64]] = []
    for geom in land.geometry:
        for p in geom.geoms if isinstance(geom, MultiPolygon) else [geom]:
            rings.append(np.asarray(p.exterior.coords))
    return rings


def hex_map(
    cells: list[str] | NDArray[np.str_],
    values: NDArray[np.floating],
    *,
    title: str,
    units: str,
    path: Path,
    cmap: str | Colormap = "viridis",
    vmin: float | None = None,
    vmax: float | None = None,
    diverging: bool = False,
    levels: list[float] | None = None,
    subtitle: str | None = None,
    source: str | None = None,
) -> Path:
    """Draw a global map of per-cell values and save it as PNG."""
    verts, owner = _projected_polys(tuple(str(c) for c in cells))
    vals = np.asarray(values, dtype=np.float64)[owner]
    finite = vals[np.isfinite(vals)]
    lo = vmin if vmin is not None else float(np.nanpercentile(finite, 2))
    hi = vmax if vmax is not None else float(np.nanpercentile(finite, 98))
    cm = plt.get_cmap(cmap) if isinstance(cmap, str) else cmap
    norm: Normalize
    if levels is not None:
        norm = BoundaryNorm(levels, cm.N, extend="both")
    elif diverging:
        m = max(abs(lo), abs(hi)) or 1.0
        norm = TwoSlopeNorm(vcenter=0.0, vmin=-m, vmax=m)
    else:
        norm = Normalize(lo, hi)

    fig, ax = plt.subplots(figsize=(11, 5.6), dpi=150)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.add_collection(
        PolyCollection(_land_outline(), facecolor="#eceff1", edgecolor="none", zorder=0)
    )
    colors = cm(norm(np.where(np.isfinite(vals), vals, np.nan)))
    colors[~np.isfinite(vals)] = (0.82, 0.84, 0.86, 1.0)
    ax.add_collection(
        PolyCollection(verts, facecolors=colors, edgecolors=colors, linewidths=0.15, zorder=1)
    )
    ax.add_collection(
        PolyCollection(
            _land_outline(), facecolor="none", edgecolor="#9aa5b1", linewidths=0.3, zorder=2
        )
    )
    ax.set_xlim(-1.75e7, 1.75e7)
    ax.set_ylim(-6.6e6, 8.6e6)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(title, loc="left", fontsize=13, color=INK, fontweight="bold", pad=18)
    if subtitle:
        ax.text(0.0, 1.015, subtitle, transform=ax.transAxes, fontsize=9, color=MUTED)
    sm = plt.cm.ScalarMappable(norm=norm, cmap=cm)
    cb = fig.colorbar(
        sm, ax=ax, orientation="horizontal", fraction=0.04, pad=0.02, aspect=45, shrink=0.6
    )
    cb.set_label(units, fontsize=9, color=INK)
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=8, colors=INK)
    if source:
        fig.text(0.01, 0.01, source, fontsize=7, color=MUTED)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path
