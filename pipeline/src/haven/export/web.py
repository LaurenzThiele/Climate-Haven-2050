"""Export compact, lazily loadable assets for the web app (``web/public/data``).

Layout (all little-endian typed arrays; ``manifest.json`` describes every file and field):

* ``cells.bin``     Uint32 pairs (low, high) of each H3 index, in table order.
* ``context.bin``   Float32 population, Uint16 country / region / place lookup indices.
* ``base.bin``      Per indicator: Uint16 quantised baseline value and Uint16 normalised score.
* ``{scenario}.bin`` Per indicator: Uint16 2050 value, Uint8 low/high (quantised on the same
  range), Uint8 model agreement, Uint16 normalised score; then rank-stability and analogue fields.
* ``lookup.json``   Country, region and place names.
* ``countries.geojson`` Simplified Natural Earth 1:50m country outlines for the basemap.

Every file except ``manifest.json`` is stored gzip-compressed (``*.gz``, deterministic, mtime 0)
and decompressed in the browser with ``DecompressionStream``; static hosts such as GitHub Pages do
not compress binary files themselves.

Missing values use the maximum code (65535 / 255). Values are decoded as
``lo + code / (max_code − 1) × (hi − lo)``. Reference Combined scores computed in Python are
included so the browser's re-implementation of the scoring model can be checked for parity.
"""

from __future__ import annotations

import gzip
import json
import logging
from pathlib import Path
from typing import Any

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
from numpy.typing import NDArray

from haven.analogs.match import ANALOGS_PATH
from haven.config import load_climate, load_indicators
from haven.export.regions_web import export_regions, majority_unit, region_names
from haven.paths import PROCESSED_DIR, WEB_DATA_DIR, WEB_REF_DIR
from haven.regions import MIGRATION_CELLS_PATH, load_regions
from haven.score.model import load_scoring
from haven.score.pipeline import SCORES_PATH
from haven.sources.registry import load_sources, natural_earth
from haven.tables import BASELINE_PATH, FUTURE_PATH
from haven.validate.uncertainty import UNCERTAINTY_PATH

log = logging.getLogger(__name__)

U16_NAN = 65535
U8_NAN = 255


def quantise(
    values: NDArray[np.floating], lo: float, hi: float, bits: int
) -> NDArray[np.unsignedinteger]:
    """Linear quantisation to ``bits`` (8 or 16) with the top code reserved for NaN."""
    top = (1 << bits) - 1
    span = hi - lo if hi > lo else 1.0
    v = np.asarray(values, dtype=np.float64)
    q = np.round((np.clip(v, lo, hi) - lo) / span * (top - 1))
    q[~np.isfinite(v)] = top
    return q.astype(np.uint16 if bits == 16 else np.uint8)


def dequantise(
    codes: NDArray[np.unsignedinteger], lo: float, hi: float, bits: int
) -> NDArray[np.float64]:
    """Inverse of :func:`quantise`."""
    top = (1 << bits) - 1
    c = codes.astype(np.float64)
    out = lo + c / (top - 1) * (hi - lo)
    out[codes == top] = np.nan
    return out


class BinWriter:
    """Accumulates typed arrays into one binary file and records their byte offsets.

    Multi-byte fields are stored byte-shuffled (all first bytes, then all second bytes, …), which
    roughly halves what gzip has to store for slowly varying codes. ``delta=True`` additionally
    stores successive differences (wrapping) of an unsigned field, for sorted index lists. Both
    are recorded in the field's ``enc`` list and undone by the browser on first access.
    """

    def __init__(self) -> None:
        self.parts: list[bytes] = []
        self.fields: dict[str, dict[str, Any]] = {}
        self.offset = 0

    def add(self, name: str, arr: NDArray[Any], *, delta: bool = False, **meta: Any) -> None:
        a = np.ascontiguousarray(arr)
        pad = (-self.offset) % 4  # keep every array 4-byte aligned for typed-array views
        if pad:
            self.parts.append(b"\x00" * pad)
            self.offset += pad
        dtype = {
            np.dtype("uint8"): "u8",
            np.dtype("uint16"): "u16",
            np.dtype("uint32"): "u32",
            np.dtype("int32"): "i32",
            np.dtype("float32"): "f32",
        }[a.dtype]
        le = a.astype(a.dtype.newbyteorder("<"))
        enc: list[str] = []
        if delta:
            if dtype not in ("u16", "u32"):
                raise ValueError(f"delta encoding needs an unsigned field, got {dtype}")
            le = np.diff(le, prepend=le.dtype.type(0))  # unsigned: wraps modulo 2^bits
            enc.append("delta")
        raw = le.tobytes()
        if a.itemsize > 1 and a.size:
            raw = np.frombuffer(raw, np.uint8).reshape(-1, a.itemsize).T.tobytes()
            enc.append("shuffle")
        if enc:
            meta = {"enc": enc, **meta}
        self.fields[name] = {"offset": self.offset, "length": int(a.size), "dtype": dtype, **meta}
        self.parts.append(raw)
        self.offset += len(raw)

    def write(self, path: Path) -> int:
        path.write_bytes(b"".join(self.parts))
        return self.offset


def _findings(scenarios: list[str]) -> dict[str, Any]:
    """Headline statistics from the migration and housing analyses (empty when not run)."""
    out: dict[str, Any] = {}
    mig_path = PROCESSED_DIR / "migration_summary.json"
    if mig_path.exists():
        mig = json.loads(mig_path.read_text())
        out["migration"] = {
            "world_rate": mig["global_mean_rate"],
            "density_rho": mig["density"]["rho_within_country"],
            "change_rho": {
                s: mig["scenarios"][s]["change"]["rho_within_country"]
                for s in scenarios
                if s in mig["scenarios"]
            },
        }
    hou_path = PROCESSED_DIR / "housing_summary.json"
    if hou_path.exists():
        hou = json.loads(hou_path.read_text())
        out["housing"] = {
            "countries": hou["countries"],
            "population_bn": hou["population_bn"],
            "migration_rho": hou["growth_vs"]["net_migration"],
            "change_rho": {
                s: hou["scenarios"][s]["growth_vs_change"]
                for s in scenarios
                if s in hou["scenarios"]
            },
        }
    return out


def _housing_fields(ctx: BinWriter, base: pd.DataFrame, src: dict[str, Any]) -> dict[str, Any]:
    """House-price growth (absolute and relative to the country) and relative level per cell."""
    from haven.housing import HOUSING_CELLS_PATH, HOUSING_META_PATH

    hs = pd.read_parquet(HOUSING_CELLS_PATH)
    if not (hs["h3"].to_numpy() == base["h3"].to_numpy()).all():
        raise ValueError("housing table is not aligned; rerun `haven housing`")
    meta = json.loads(HOUSING_META_PATH.read_text())
    ranges = {}
    for col in ("growth", "rel_growth", "rel_level"):
        v = hs[col].to_numpy(np.float64)
        r = (float(np.nanmin(v)), float(np.nanmax(v)))
        ranges[col] = r
        ctx.add(f"housing.{col}", quantise(v, *r, 16))
    ctx.add("housing.level", hs["level"].to_numpy(np.float32))
    ctx.add("housing.unit", (hs["unit"].to_numpy() + 1).astype(np.uint8))  # 0 = no data
    return {
        "ranges": ranges,
        "units": meta,
        "sources": {
            k: {"name": src[k].name, "licence": src[k].licence, "url": src[k].url}
            for k in sorted({m["source"] for m in meta})
        },
    }


def ref_code(value16: NDArray[np.uint16]) -> NDArray[np.int64]:
    """8-bit code nearest to a 16-bit code on the same range (integer maths, as in the browser)."""
    return (value16.astype(np.int64) * 254 + 32767) // 65534


def offset_codes(
    codes8: NDArray[np.uint8], value16: NDArray[np.uint16], sign: int
) -> NDArray[np.uint8] | None:
    """Store an 8-bit low/high code as its (wrapping) offset from the central value's code.

    The bounds sit close to the central estimate, so offsets are mostly small numbers that compress
    far better than absolute codes. Lossless: returns ``None`` (store absolute codes) unless the
    bound is missing exactly where the central value is.
    """
    if not np.array_equal(codes8 == U8_NAN, value16 == U16_NAN):
        return None
    r = ref_code(value16)
    stored = ((codes8.astype(np.int64) - r) * sign) % 256
    back = (r + sign * stored) % 256
    back[value16 == U16_NAN] = U8_NAN
    if not np.array_equal(back, codes8):
        raise AssertionError("offset encoding is not lossless")
    return stored.astype(np.uint8)


def _norm_u8(v: NDArray[np.floating]) -> NDArray[np.uint8]:
    return quantise(v, 0.0, 1.0, 8).astype(np.uint8)


def _norm_u16(v: NDArray[np.floating]) -> NDArray[np.uint16]:
    """Scores the browser recombines (indicator norms, reference scores): 16-bit for parity."""
    return quantise(v, 0.0, 1.0, 16).astype(np.uint16)


def _lookup(values: pd.Series) -> tuple[list[str], NDArray[np.uint16]]:
    cats = pd.Categorical(values.fillna("—"))
    return [str(c) for c in cats.categories], cats.codes.astype(np.uint16)


def export_basemap(out_dir: Path) -> int:
    """Simplified country outlines (GeoJSON, 3-decimal coordinates)."""
    gdf = gpd.read_file(natural_earth("countries_50m"))[["ADM0_A3", "NAME", "geometry"]]
    gdf["geometry"] = gdf.geometry.simplify(0.02, preserve_topology=True)
    path = out_dir / "countries.geojson"
    gdf.to_file(path, driver="GeoJSON", COORDINATE_PRECISION=3)
    return path.stat().st_size


def gzip_file(path: Path) -> Path:
    """Replace ``path`` with a deterministic ``path.gz`` (no timestamp or file name inside)."""
    out = path.with_name(path.name + ".gz")
    with out.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
        gz.write(path.read_bytes())
    path.unlink()
    return out


def round_mantissa(v: NDArray[np.floating], bits: int = 10) -> NDArray[np.float32]:
    """Float32 values with all but the top ``bits`` mantissa bits zeroed (relative error < 2^-bits).

    The result still decodes as ordinary Float32 but compresses far better.
    """
    a = np.ascontiguousarray(v, dtype=np.float32).copy()
    u = a.view(np.uint32)
    u &= np.uint32((0xFFFFFFFF << (23 - bits)) & 0xFFFFFFFF)
    return a


def run_export(out_dir: Path = WEB_DATA_DIR, ref_dir: Path = WEB_REF_DIR) -> dict[str, int]:
    """Write all web assets and return their sizes in bytes.

    The Python reference scores that the web parity test checks against go to ``ref_dir``
    (a test fixture), not to the served data, so visitors do not download them.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    ref_dir.mkdir(parents=True, exist_ok=True)
    for stale in [*out_dir.glob("*.bin"), *out_dir.glob("*.gz"), *out_dir.glob("*.geojson")]:
        stale.unlink()
    reg = load_indicators()
    cfg = load_scoring()
    ccfg = load_climate()
    scenarios = ccfg.periods["future"].scenarios
    base = pd.read_parquet(BASELINE_PATH)
    fut = pd.read_parquet(FUTURE_PATH)
    scores = pd.read_parquet(SCORES_PATH)
    unc = pd.read_parquet(UNCERTAINTY_PATH)
    ana = pd.read_parquet(ANALOGS_PATH)
    for df in (fut, scores, unc, ana):
        if not (df["h3"].to_numpy() == base["h3"].to_numpy()).all():
            raise ValueError("processed tables are not aligned")
    n = len(base)
    sizes: dict[str, int] = {}

    # Cells and context.
    ints = np.array([h3.str_to_int(c) for c in base["h3"]], dtype=np.uint64)
    pairs = np.empty(2 * n, dtype=np.uint32)
    pairs[0::2] = (ints & 0xFFFFFFFF).astype(np.uint32)
    pairs[1::2] = (ints >> 32).astype(np.uint32)
    (out_dir / "cells.bin").write_bytes(pairs.astype("<u4").tobytes())
    sizes["cells.bin"] = pairs.nbytes
    countries, c_idx = _lookup(base["country"])
    regs = load_regions()
    cnames: dict[str, str] = {
        str(k): str(v)
        for k, v in base.dropna(subset=["iso3"]).groupby("iso3")["country"].first().items()
    }
    regions = [*region_names(regs, cnames).tolist(), "—"]
    major = majority_unit(regs["adm1"].share)
    r_idx = np.where(major >= 0, major, len(regions) - 1).astype(np.uint16)
    mig = pd.read_parquet(MIGRATION_CELLS_PATH)
    if not (mig["h3"].to_numpy() == base["h3"].to_numpy()).all():
        raise ValueError("migration table is not aligned; rerun `haven regions`")
    mig_v = mig["net_migration"].to_numpy(np.float64)
    mig_range = (float(np.nanmin(mig_v)), float(np.nanmax(mig_v)))
    places, p_idx = _lookup(
        base["place"].astype(str) + ", " + base["place_country"].fillna("").astype(str)
    )
    ctx = BinWriter()
    ctx.add("population", base["population"].fillna(0).to_numpy(np.float32))
    ctx.add("country", c_idx)
    ctx.add("region", r_idx)
    ctx.add("place", p_idx)
    ctx.add("adaptive", _norm_u8(scores["adaptive_capacity"].to_numpy()))
    ctx.add("migration", quantise(mig_v, *mig_range, 16))
    housing_meta = _housing_fields(ctx, base, load_sources())
    sizes["context.bin"] = ctx.write(out_dir / "context.bin")
    region_fields, region_lookup, sizes["regions.bin"], sizes["adm1.geojson"] = export_regions(
        out_dir, regs, cnames
    )
    (out_dir / "lookup.json").write_text(
        json.dumps(
            {"countries": countries, "regions": regions, "places": places, **region_lookup},
            ensure_ascii=False,
        )
    )
    sizes["lookup.json"] = (out_dir / "lookup.json").stat().st_size

    # Indicator value ranges shared by baseline and all scenarios.
    ranges: dict[str, tuple[float, float]] = {}
    for ind in reg.indicators:
        cols = [f"{ind.id}__base"] + [
            f"{ind.id}__{s}__{k}" for s in scenarios for k in ("p50", "lo", "hi")
        ]
        vals = np.concatenate(
            [(base[c] if c in base else fut[c]).to_numpy(np.float64) for c in cols]
        )
        vals = vals[np.isfinite(vals)]
        ranges[ind.id] = (float(vals.min()), float(vals.max()))

    bw = BinWriter()
    for ind in reg.indicators:
        lo, hi = ranges[ind.id]
        bw.add(f"{ind.id}.value", quantise(base[f"{ind.id}__base"].to_numpy(), lo, hi, 16))
        if ind.in_score:
            bw.add(f"{ind.id}.norm", _norm_u16(scores[f"n__{ind.id}__base"].to_numpy()))
    sizes["base.bin"] = bw.write(out_dir / "base.bin")
    base_fields = bw.fields

    scen_fields: dict[str, Any] = {}
    ref_fields: dict[str, Any] = {}
    row_of = {c: i for i, c in enumerate(base["h3"])}
    for s in scenarios:
        sw = BinWriter()
        for ind in reg.indicators:
            lo, hi = ranges[ind.id]
            value = quantise(fut[f"{ind.id}__{s}__p50"].to_numpy(), lo, hi, 16)
            sw.add(f"{ind.id}.value", value)
            for k, sign in (("lo", -1), ("hi", 1)):
                codes = quantise(fut[f"{ind.id}__{s}__{k}"].to_numpy(), lo, hi, 8)
                off = offset_codes(codes, value, sign)
                if off is None:
                    sw.add(f"{ind.id}.{k}", codes)
                else:
                    sw.add(f"{ind.id}.{k}", off, ref={"field": f"{ind.id}.value", "sign": sign})
            sw.add(f"{ind.id}.agree", _norm_u8(fut[f"{ind.id}__{s}__agree"].to_numpy()))
            if ind.in_score:
                sw.add(f"{ind.id}.norm", _norm_u16(scores[f"n__{ind.id}__{s}"].to_numpy()))
        sw.add("population_2050", round_mantissa(base[f"population_2050_{s}"].fillna(0).to_numpy()))
        sw.add("model_top10", _norm_u8(unc[f"model_top10_share__{s}"].to_numpy()))
        sw.add("weight_top10", _norm_u8(unc[f"weight_top10_share__{s}"].to_numpy()))
        sw.add("change_agree", _norm_u8(unc[f"model_change_agree__{s}"].to_numpy()))
        analog_rows = np.array(
            [row_of.get(a, -1) if isinstance(a, str) else -1 for a in ana[f"analog__{s}"]],
            dtype=np.int32,
        )
        sw.add("analog", analog_rows)
        sw.add("analog_dist", quantise(ana[f"analog_dist__{s}"].to_numpy(), 0.0, 5.0, 8))
        sw.add("analog_novel", ana[f"analog_novel__{s}"].to_numpy().astype(np.uint8))
        sizes[f"{s}.bin"] = sw.write(out_dir / f"{s}.bin")
        scen_fields[s] = sw.fields
        rw = BinWriter()
        for p in cfg.presets:
            rw.add(f"ref.{p}.combined", _norm_u16(scores[f"{p}__combined_{s}"].to_numpy()))
        rw.add(
            "ref.haven_today", _norm_u16(scores[f"{cfg.default_preset}__haven_today"].to_numpy())
        )
        rw.write(ref_dir / f"ref_{s}.bin")
        gzip_file(ref_dir / f"ref_{s}.bin")
        ref_fields[s] = rw.fields
    (ref_dir / "ref_manifest.json").write_text(json.dumps({"fields": ref_fields}, indent=1))

    sizes["countries.geojson"] = export_basemap(out_dir)
    files = {
        "cells": "cells.bin",
        "context": "context.bin",
        "lookup": "lookup.json",
        "base": "base.bin",
        "countries": "countries.geojson",
        "regions": "regions.bin",
        "adm1": "adm1.geojson",
        **{s: f"{s}.bin" for s in scenarios},
    }
    raw_sizes = dict(sizes)
    for key, name in files.items():
        files[key] = gzip_file(out_dir / name).name
    sizes = {f"{k}.gz": (out_dir / f"{k}.gz").stat().st_size for k in raw_sizes}
    src = load_sources()
    manifest = {
        "version": 1,
        "n_cells": n,
        "h3_resolution": 4,
        "scenarios": [{"id": s, **ccfg.scenarios[s].model_dump()} for s in scenarios],
        "models": ccfg.model_names,
        "baseline_period": "1995–2014",
        "future_period": "2041–2060",
        "indicators": [
            {
                "id": i.id,
                "name": i.name,
                "theme": i.theme,
                "units": i.units,
                "direction": i.direction,
                "optimum": i.optimum,
                "in_score": i.in_score,
                "description": i.description.strip(),
                "range": ranges[i.id],
                "source": src[i.source].name,
                "licence": i.licence,
                "has_ensemble": i.method in ("nex_ensemble", "gaez"),
                "range_label": "AR6 likely range (17–83 %)"
                if i.method == "coastal"
                else (
                    "single projection"
                    if i.method == "aqueduct"
                    else "10th–90th percentile of models"
                ),
            }
            for i in reg.indicators
        ],
        "themes": sorted({i.theme for i in reg.scored}),
        "presets": {k: v.model_dump() for k, v in cfg.presets.items()},
        "default_preset": cfg.default_preset,
        "blend": cfg.blend.model_dump(),
        "rankings": cfg.rankings.model_dump(),
        "files": files,
        "fields": {
            "context": ctx.fields,
            "base": base_fields,
            "regions": region_fields,
            **scen_fields,
        },
        "migration": {
            "range": mig_range,
            "units": "net migrants per 1,000 people per year, 2000–2019",
            "source": src["niva_migration"].name,
        },
        "housing": housing_meta,
        "findings": _findings(scenarios),
        "sizes": sizes,
        "raw_sizes": raw_sizes,
        "attribution": [{"name": v.name, "licence": v.licence, "url": v.url} for v in src.values()],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    sizes["manifest.json"] = (out_dir / "manifest.json").stat().st_size
    total = sum(sizes.values())
    log.info("uncompressed: %.2f MB", sum(raw_sizes.values()) / 1e6)
    log.info(
        "web assets: %.2f MB total (compressed); %s",
        total / 1e6,
        {k: f"{v / 1e6:.2f} MB" for k, v in sizes.items()},
    )
    return sizes
