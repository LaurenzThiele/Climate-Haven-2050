"""Are house prices rising faster where the climate will change less? Local prices vs Haven scores.

The unit of analysis is the H3 cell (population-weighted). Each cell carries the house-price
growth of the finest official source that covers it (``haven.housing``), expressed relative to
its country (percentage points per year above or below the national mean of the same source),
so price indices, medians and asking prices from different countries can be pooled.

Statistics compare cells within the same country only. Coarse sources (an OECD region covering
dozens of cells) repeat one value over many cells, so their countries contribute few
independent observations: the per-country table gives both the number of cells and of people.

All of it is association over 2015–2024: house prices follow jobs, incomes, interest rates and
supply far more than climate, and the Haven change is a projection buyers could not see.

Outputs: ``data/processed/housing_summary.json``, ``docs/housing.md`` and figures.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from numpy.typing import NDArray

from haven.config import load_climate
from haven.housing import HOUSING_CELLS_PATH, HOUSING_META_PATH, Y0, Y1
from haven.paths import DOCS_DIR, FIGURES_DIR, PROCESSED_DIR
from haven.regions import MIGRATION_CELLS_PATH
from haven.report.migration import HAIR, INK, MUTED, _within, wcorr, wrank
from haven.report.palette import DIVERGING
from haven.score.model import load_scoring
from haven.score.pipeline import SCORES_PATH
from haven.sources.registry import load_sources
from haven.tables import BASELINE_PATH

log = logging.getLogger(__name__)

SUMMARY_PATH: Path = PROCESSED_DIR / "housing_summary.json"
DOC_PATH: Path = DOCS_DIR / "housing.md"
FIFTHS = 5
# Countries need this many cells with data to get their own row.
MIN_COUNTRY_CELLS = 20
SOURCE_LINE = (
    "Climate Haven 2050 · house prices: RWI-GEO-REDX, UK HPI, FHFA, SCB, MLIT, OECD RHPI; "
    "Haven scores: NEX-GDDP-CMIP6 and others"
)


def cell_table() -> pd.DataFrame:
    """Cells with housing data, Haven scores, migration and population."""
    base = pd.read_parquet(BASELINE_PATH)
    sc = pd.read_parquet(SCORES_PATH)
    hs = pd.read_parquet(HOUSING_CELLS_PATH)
    mig = pd.read_parquet(MIGRATION_CELLS_PATH)
    p = load_scoring().default_preset
    df = pd.DataFrame(
        {
            "h3": base["h3"].to_numpy(),
            # The source's country: within-country statistics compare like with like.
            "iso3": hs["iso3"].fillna("").to_numpy(),
            "population": np.nan_to_num(base["population"].to_numpy(dtype=np.float64)),
            "haven_today": sc[f"{p}__haven_today"].to_numpy(),
            "net_migration": mig["net_migration"].to_numpy(),
            "source": hs["source"].to_numpy(),
            "growth": hs["growth"].to_numpy(),
            "rel_growth": hs["rel_growth"].to_numpy(),
            "rel_level": hs["rel_level"].to_numpy(),
        }
    )
    for s in load_climate().periods["future"].scenarios:
        df[f"change_{s}"] = sc[f"{p}__change_{s}"].to_numpy()
        df[f"haven_{s}"] = sc[f"{p}__haven_{s}"].to_numpy()
    return df[df["source"].notna() & (df["population"] > 0)].reset_index(drop=True)


def within_rho(d: pd.DataFrame, x: str, y: str) -> tuple[float, int]:
    """Population-weighted Spearman of ``x`` and ``y`` within countries, and cells used."""
    ok = np.isfinite(d[x].to_numpy(dtype=float)) & np.isfinite(d[y].to_numpy(dtype=float))
    s = d[ok]
    if len(s) < 3:
        return float("nan"), len(s)
    w = s["population"].to_numpy()
    iso = s["iso3"].to_numpy(dtype=object)
    return wcorr(_within(s[x].to_numpy(), iso, w), _within(s[y].to_numpy(), iso, w), w), len(s)


def _country_pct(d: pd.DataFrame, col: str) -> NDArray[np.float64]:
    """Population-weighted percentile of ``col`` within each cell's country."""
    out = np.full(len(d), np.nan)
    for _, grp in d.groupby("iso3").groups.items():
        ix = np.asarray(grp)
        v = d.loc[ix, col].to_numpy(dtype=float)
        ok = np.isfinite(v)
        if ok.sum() >= 2:
            out[ix[ok]] = wrank(v[ok], d.loc[ix[ok], "population"].to_numpy())
    return out


def compute(d: pd.DataFrame) -> dict[str, Any]:
    """Within-country associations and fifths for every scenario."""
    scen = load_climate().periods["future"].scenarios
    labels = {s: v.label for s, v in load_climate().scenarios.items()}
    g = d[np.isfinite(d["rel_growth"])]
    d = d.assign(log_people=np.log10(d["population"] + 1))
    out: dict[str, Any] = {
        "years": [Y0, Y1],
        "n_cells": len(g),
        "population_bn": float(g["population"].sum() / 1e9),
        "countries": int(g["iso3"].nunique()),
        "level_cells": int(np.isfinite(d["rel_level"]).sum()),
        "level_countries": sorted(d.loc[np.isfinite(d["rel_level"]), "iso3"].unique().tolist()),
        "growth_vs": {},
        "level_vs": {},
        "scenarios": {},
    }
    for col in ("haven_today", "net_migration", "log_people"):
        out["growth_vs"][col] = within_rho(d, "rel_growth", col)[0]
        out["level_vs"][col] = within_rho(d, "rel_level", col)[0]
    for s in scen:
        pct = _country_pct(d, f"change_{s}")
        f = np.minimum(np.floor(np.nan_to_num(pct, nan=-1.0) * FIFTHS), FIFTHS - 1)
        rows = []
        for k in range(FIFTHS):
            m = (f == k) & np.isfinite(d["rel_growth"].to_numpy())
            w = d.loc[m, "population"]
            rows.append(
                {
                    "fifth": k + 1,
                    "change": float(np.average(d.loc[m, f"change_{s}"], weights=w)),
                    "rel_growth": float(np.average(d.loc[m, "rel_growth"], weights=w)),
                    "population_m": float(w.sum() / 1e6),
                }
            )
        countries: list[dict[str, Any]] = []
        for iso, c in d.groupby("iso3"):
            cg = c[np.isfinite(c["rel_growth"])]
            if len(cg) < MIN_COUNTRY_CELLS:
                continue
            countries.append(
                {
                    "iso3": str(iso),
                    "source": str(cg["source"].mode().to_numpy()[0]),
                    "cells": len(cg),
                    "population_m": float(cg["population"].sum() / 1e6),
                    "growth": float(np.average(cg["growth"], weights=cg["population"])),
                    "rho_change": within_rho(c, "rel_growth", f"change_{s}")[0],
                    "rho_migration": within_rho(c, "rel_growth", "net_migration")[0],
                }
            )
        out["scenarios"][s] = {
            "label": labels[s],
            "growth_vs_change": within_rho(d, "rel_growth", f"change_{s}")[0],
            "growth_vs_haven_2050": within_rho(d, "rel_growth", f"haven_{s}")[0],
            "level_vs_change": within_rho(d, "rel_level", f"change_{s}")[0],
            "fifths": rows,
            "countries": sorted(countries, key=lambda r: -r["population_m"]),
        }
    return out


def _fifths_figure(f: dict[str, Any], s: str, path: Path) -> Path:
    rows = f["scenarios"][s]["fifths"]
    fig, ax = plt.subplots(figsize=(7.6, 4.0), dpi=150)
    x = np.arange(len(rows))
    vals = [r["rel_growth"] for r in rows]
    ax.bar(
        x,
        vals,
        width=0.62,
        color=[DIVERGING[6] if v >= 0 else DIVERGING[2] for v in vals],
        edgecolor="white",
        linewidth=2,
    )
    ax.axhline(0, color=INK, linewidth=0.8)
    for i, v in enumerate(vals):
        ax.text(i, v, f"{v:+.2f}", ha="center", va="bottom" if v >= 0 else "top", fontsize=9)
    names = [
        f"{'Steepest decline' if i == 0 else 'Mildest change' if i == len(rows) - 1 else ''}\n"
        f"{r['change'] * 100:+.1f} points"
        for i, r in enumerate(rows)
    ]
    ax.set_xticks(x, names, fontsize=8.5, color=INK)
    ax.set_ylabel(
        f"House-price growth {Y0}–{Y1}\nvs national mean (pp per year)", fontsize=9, color=INK
    )
    ax.tick_params(axis="y", labelsize=8, colors=MUTED)
    ax.grid(axis="y", color=HAIR, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(HAIR)
    ax.set_title(
        f"House prices by how much the climate will change ({f['scenarios'][s]['label']})",
        loc="left",
        fontsize=11,
        color=INK,
        fontweight="bold",
    )
    ax.text(
        0,
        1.02,
        "Cells with local price data split into fifths of projected Haven change within their "
        "own country; population-weighted mean growth relative to the country.",
        transform=ax.transAxes,
        fontsize=7.5,
        color=MUTED,
    )
    fig.text(0.01, -0.02, SOURCE_LINE, fontsize=6.5, color=MUTED)
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def _p(v: float) -> str:
    return "–" if not np.isfinite(v) else f"{v:+.2f}"


def render(f: dict[str, Any]) -> str:
    """Markdown report."""
    sids = list(f["scenarios"])
    a = f["scenarios"][sids[0]]
    src = load_sources()
    meta = json.loads(HOUSING_META_PATH.read_text())
    used = list(dict.fromkeys(m["source"] for m in meta))
    lvl = ", ".join(f["level_countries"])
    lines = [
        "# Are house prices moving towards better climates?",
        "",
        "*Generated by `haven housing` from official local house-price data and the Haven scores "
        f"(Balanced weighting). Nominal growth {Y0}–{Y1}. Associations only, not causes.*",
        "",
        "## Data",
        "",
        "| Source | Coverage | Measure | Licence |",
        "|---|---|---|---|",
    ]
    for k in used:
        s = src[k]
        lic = " ".join(s.licence.split())
        prov = s.provider.split("(")[0].strip()
        lines.append(f"| [{s.name}]({s.url}) | {s.resolution} | {prov} | {lic} |")
    lines += [
        "",
        f"{f['n_cells']:,} H3 cells in {f['countries']} countries, home to "
        f"{f['population_bn']:.2f} bn people, have a local growth rate; {f['level_cells']:,} "
        f"also have a price level ({lvl}).",
        "",
        "## Method",
        "",
        "* **Growth:** log-annualised nominal change between the two end years, per source unit "
        "(US county, UK local authority, Swedish and Norwegian municipality, Polish powiat, "
        "Dutch municipality, French département, Irish county, Taiwanese county, Chinese city, "
        "Colombian metropolitan area, German 1 km grid and Japanese survey points aggregated "
        "per cell, OECD region). Where a source starts later (Colombia, 2016) or ends earlier "
        "(Australia, 2021) its own years are used. Chinese growth chains the NBS month-on-month "
        "index of second-hand homes; Taiwanese and French growth compares median prices per m² "
        "of recorded sales.",
        "* **Several sources in one country:** the finest source fills a cell first; the OECD "
        "regional index fills the cells a national source does not reach (merged Dutch "
        "municipalities, Alsace-Moselle, which DVF does not cover).",
        "* **Relative to the country:** each cell's growth minus the population-weighted mean of "
        "the same source in the same country. Inflation, interest rates and national policy "
        "cancel out; what is left is where in a country prices rose faster.",
        "* **Statistics:** population-weighted Spearman correlations within countries (country "
        "fixed effect on the rank scale), as in the migration analysis.",
        "",
        "## Results",
        "",
        "| Relative price growth vs | ρ within country |",
        "|---|---:|",
        f"| Haven today | {_p(f['growth_vs']['haven_today'])} |",
    ]
    for s in sids:
        c = f["scenarios"][s]
        lines.append(f"| Haven change ({c['label']}) | {_p(c['growth_vs_change'])} |")
        lines.append(f"| Haven 2050 ({c['label']}) | {_p(c['growth_vs_haven_2050'])} |")
    lines += [
        f"| Net migration 2000–2019 | {_p(f['growth_vs']['net_migration'])} |",
        f"| People per cell (log) | {_p(f['growth_vs']['log_people'])} |",
        "",
        f"Price **levels** ({lvl}; relative to the country mean) vs Haven today: "
        f"{_p(f['level_vs']['haven_today'])}; vs Haven change ({a['label']}): "
        f"{_p(a['level_vs_change'])}; vs people per cell: {_p(f['level_vs']['log_people'])}.",
        "",
        f"### By projected change within each country ({a['label']})",
        "",
        "| Fifth | Haven change (points) | Price growth vs country (pp/yr) | People (M) |",
        "|---|---:|---:|---:|",
    ]
    tag = {1: " (steepest decline)", FIFTHS: " (mildest change)"}
    for r in a["fifths"]:
        lines.append(
            f"| {r['fifth']}{tag.get(r['fifth'], '')} | {r['change'] * 100:+.1f} | "
            f"{r['rel_growth']:+.2f} | {r['population_m']:,.0f} |"
        )
    lines += [
        "",
        f"![House prices by fifth of projected change](figures/housing_by_change_{sids[0]}.png)",
        "",
        f"### By country ({a['label']})",
        "",
        "| Country | Main source | Cells | People (M) | Growth (%/yr, nominal) | "
        "ρ with Haven change | ρ with net migration |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in a["countries"]:
        lines.append(
            f"| {r['iso3']} | {r['source']} | {r['cells']} | {r['population_m']:.0f} | "
            f"{r['growth']:+.1f} | {_p(r['rho_change'])} | {_p(r['rho_migration'])} |"
        )
    lines += [
        "",
        "## Limitations",
        "",
        "* Sources differ: hedonic asking-price indices (Germany), mix-adjusted average prices "
        "(UK), average or median prices not quality adjusted (Sweden, Norway, Poland, the "
        "Netherlands, France, Ireland, Taiwan), official land prices (Japan), new dwellings "
        "only (Colombia), official city indices (China), repeat-sales or hedonic indices (US, "
        "OECD countries). Only within-country comparisons are made for that reason.",
        "* China covers the 70 NBS cities only (about 480 M people), and only the index; the "
        "underlying NBS terms of use could not be verified (see the sources table).",
        "* OECD regions are large: one value covers a whole state or province, so those "
        "countries add few independent observations.",
        "* Nominal growth. Relative growth is unaffected by national inflation, but the "
        "national figures in the country table are not comparable across countries.",
        "* The OECD licence could not be verified from the build environment (see the sources "
        "table); RWI-GEO-REDX forbids redistributing the dataset, so only cell aggregates are "
        "published.",
        "* Prices follow jobs, incomes, credit and supply. Nothing here says climate moves "
        "prices; the question is only whether recent price growth is pointing towards places "
        "whose climate will change less.",
        "",
    ]
    return "\n".join(lines)


def run_housing() -> dict[str, Any]:
    """Build the cell table, statistics, figure and docs/housing.md."""
    d = cell_table()
    f = compute(d)
    SUMMARY_PATH.write_text(json.dumps(f, indent=1, ensure_ascii=False, default=float))
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    for s in f["scenarios"]:
        _fifths_figure(f, s, FIGURES_DIR / f"housing_by_change_{s}.png")
    DOC_PATH.write_text(render(f))
    log.info("housing analysis written: %s", DOC_PATH)
    return f
