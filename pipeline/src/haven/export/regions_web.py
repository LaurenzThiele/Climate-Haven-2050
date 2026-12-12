"""Web assets for the administrative regions (geoBoundaries ADM1 map layer, ADM2 search).

``regions.bin`` holds, per level, a compressed-sparse-row list of the cells each unit overlaps and
the share of each cell's people that lives in the unit (u16, share × 65534). The browser computes
any region value as the population-weighted mean of its cells (weights = share × cell
population), so custom weights and every view work for regions too. ``adm1.geojson`` holds
simplified ADM1 outlines (property ``r`` = unit index); ADM2 outlines are not shipped.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import scipy.sparse as sp
from numpy.typing import NDArray

from haven.regions import Regions, load_units

log = logging.getLogger(__name__)

SIMPLIFY_DEG = 0.03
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
) -> tuple[dict[str, Any], dict[str, Any], int, int]:
    """Write regions.bin and adm1.geojson; return (fields, lookup additions, bin size, geo size)."""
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

    geo = load_units("adm1")
    if len(geo) != len(a1) or not (geo["shape_id"].to_numpy() == a1["shape_id"].to_numpy()).all():
        raise ValueError("ADM1 outlines do not match the region table; rerun `haven regions`")
    geo = geo.assign(r=np.arange(len(geo), dtype=np.int32))[["r", "geometry"]]
    geo["geometry"] = geo.geometry.simplify(SIMPLIFY_DEG, preserve_topology=True)
    geo = geo[~geo.geometry.is_empty]
    path = out_dir / "adm1.geojson"
    geo.to_file(path, driver="GeoJSON", COORDINATE_PRECISION=2)
    return bw.fields, lookup, size, path.stat().st_size


def region_names(regions: dict[str, Regions], country_names: dict[str, str]) -> pd.Series:
    """'Region · Country' labels of the ADM1 units."""
    u = regions["adm1"].units
    return u["name"].astype(str) + " · " + u["iso3"].map(lambda c: country_names.get(c, c))
