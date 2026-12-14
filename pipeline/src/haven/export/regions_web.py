"""Web assets for the administrative regions (geoBoundaries ADM1 and ADM2 map layers and search).

``regions.bin`` holds, per level, a compressed-sparse-row list of the cells each unit overlaps and
the share of each cell's people that lives in the unit (u16, share × 65534). The browser computes
any region value as the population-weighted mean of its cells (weights = share × cell
population), so custom weights and every view work for regions too.

``adm1.topo.json`` and ``adm2.topo.json`` hold the unit outlines as TopoJSON (property ``r`` = unit
index). Mapshaper simplifies them on the shared topology, so neighbouring units keep a common edge,
and the browser draws region borders, country borders and the coastline from the same arcs as
the fills. Mapshaper is pinned in ``web/package.json``.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import scipy.sparse as sp
from numpy.typing import NDArray

from haven.regions import Regions, load_units

log = logging.getLogger(__name__)

# Share of vertices kept (Visvalingam, weighted) and TopoJSON grid (world bbox / steps): ADM1 is
# drawn below zoom ~5, ADM2 up to zoom 7 (~1 km per pixel).
TOPO = {"adm1": ("1.5%", 40000), "adm2": ("0.8%", 30000)}
WEB_DIR = Path(__file__).resolve().parents[4] / "web"
SHARE_TOP = 65534


def _csr_by_unit(
    share: sp.csr_matrix,
) -> tuple[NDArray[np.uint32], NDArray[np.uint32], NDArray[np.uint16]]:
    """(ptr, cell, share) of the unit-major sparse structure; entries below 1/65534 dropped."""
    m = share.T.tocsr()
    m.data[m.data * SHARE_TOP < 0.5] = 0.0
    m.eliminate_zeros()
    m.sort_indices()
    q = np.clip(np.round(m.data * SHARE_TOP), 1, SHARE_TOP).astype(np.uint16)
    return m.indptr.astype(np.uint32), m.indices.astype(np.uint32), q


def majority_unit(share: sp.csr_matrix) -> NDArray[np.int32]:
    """Index of the unit holding most of each cell's people (-1 if none)."""
    m = share.tocsr()
    out = np.full(m.shape[0], -1, dtype=np.int32)
    for c in range(m.shape[0]):
        a, b = m.indptr[c], m.indptr[c + 1]
        if b > a:
            out[c] = int(m.indices[a + int(np.argmax(m.data[a:b]))])
    return out


def export_regions(
    out_dir: Path, regions: dict[str, Regions], country_names: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any], int, dict[str, int]]:
    """Write regions.bin and the unit outlines; return (fields, lookup, bin size, outline sizes)."""
    from haven.export.web import BinWriter

    bw = BinWriter()
    lookup: dict[str, Any] = {}
    for k, r in regions.items():
        ptr, cell, q = _csr_by_unit(r.share)
        bw.add(f"{k}.ptr", ptr)
        bw.add(f"{k}.cell", cell, delta=True)
        bw.add(f"{k}.share", q)
        log.info("%s: %d units, %d cell links", k, len(r.units), len(cell))
    a1 = regions["adm1"].units
    a2 = regions["adm2"].units
    isos = sorted(set(a1["iso3"]) | set(a2["iso3"]))
    iso_idx = {c: i for i, c in enumerate(isos)}
    bw.add("adm1.country", a1["iso3"].map(iso_idx).to_numpy(np.uint16))
    bw.add("adm2.country", a2["iso3"].map(iso_idx).to_numpy(np.uint16))
    bw.add("adm2.adm1", a2["adm1"].to_numpy(np.int32))
    lookup["region_countries"] = [country_names.get(c, c) for c in isos]
    lookup["adm1"] = [str(x) or "—" for x in a1["name"]]
    lookup["adm2"] = [str(x) or "—" for x in a2["name"]]
    size = bw.write(out_dir / "regions.bin")

    sizes = {f"{k}.topo.json": export_outlines(out_dir, k, regions[k]) for k in ("adm1", "adm2")}
    return bw.fields, lookup, size, sizes


def export_outlines(out_dir: Path, level: str, r: Regions) -> int:
    """Topology-preserving simplified outlines of one level as ``{level}.topo.json``."""
    exe = shutil.which("mapshaper", path=str(WEB_DIR / "node_modules" / ".bin"))
    if exe is None:
        raise RuntimeError("mapshaper not found; run `npm ci` in web/")
    geo = load_units(level)
    if (
        len(geo) != len(r.units)
        or not (geo["shape_id"].to_numpy() == r.units["shape_id"].to_numpy()).all()
    ):
        raise ValueError(f"{level} outlines do not match the region table; rerun `haven regions`")
    geo = geo.assign(r=np.arange(len(geo), dtype=np.int32))[["r", "geometry"]]
    pct, quant = TOPO[level]
    path = out_dir / f"{level}.topo.json"
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"{level}.geojson"
        geo.to_file(src, driver="GeoJSON")
        cmd = [exe, str(src), "name=" + level, "-simplify", pct, "weighted", "keep-shapes"]
        cmd += ["-o", f"quantization={quant}", "format=topojson", str(path)]
        subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            env={"NODE_OPTIONS": "--max-old-space-size=12000", "PATH": os.environ["PATH"]},
        )
    log.info("%s outlines: %d units, %.2f MB", level, len(geo), path.stat().st_size / 1e6)
    return path.stat().st_size


def region_names(regions: dict[str, Regions], country_names: dict[str, str]) -> pd.Series:
    """'Region · Country' labels of the ADM1 units."""
    u = regions["adm1"].units
    return u["name"].astype(str) + " · " + u["iso3"].map(lambda c: country_names.get(c, c))
