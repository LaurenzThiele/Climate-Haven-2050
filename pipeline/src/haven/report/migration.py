"""Do people move towards better climates? Observed net migration 2000–2019 vs the Haven scores.

The unit of analysis is the native unit of the migration data: the 42,621 admin-2 units of Niva
et al. (2023), each with its mean annual net migration rate (per 1,000 residents). Haven scores
are aggregated to those units as population-weighted means of the overlapping H3 cells (the same
machinery as the web app's regions).

All statistics are associations over 2000–2019 and say nothing causal: migration is driven
mostly by jobs, cities and conflict, and the Haven change is a projection to 2041–2060 that
people moving in 2000–2019 could not see. The question is whether today's flows are heading
towards or away from the places climate change will hit hardest.

Outputs: ``data/processed/migration_summary.json``, ``migration_units.csv`` (per unit),
``docs/migration.md`` and two figures in ``docs/figures``.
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
from haven.paths import DOCS_DIR, FIGURES_DIR, PROCESSED_DIR
from haven.regions import MIGRATION_CELLS_PATH, MIGRATION_YEARS, niva_regions
from haven.report.palette import MIGRATION, cmap
from haven.score.model import load_scoring
from haven.score.pipeline import SCORES_PATH
from haven.tables import BASELINE_PATH
from haven.validate.maps import hex_map

log = logging.getLogger(__name__)

SUMMARY_PATH: Path = PROCESSED_DIR / "migration_summary.json"
UNITS_PATH: Path = PROCESSED_DIR / "migration_units.csv"
DOC_PATH: Path = DOCS_DIR / "migration.md"
SOURCE = (
    "Climate Haven 2050 · net migration: Niva et al. 2023 (CC BY 4.0); "
    "Haven scores: NEX-GDDP-CMIP6, ISIMIP3b, WRI Aqueduct 4.0 and others"
)
INK = "#191919"
MUTED = "#666666"
HAIR = "#e7e7e7"
FIFTHS = 5
# Smallest unit listed by name: about a dozen 5′ pixels, so the population grids resolve it
# (smaller suburban units can inherit a whole city's people from HRSL hot spots).
MIN_LISTED_AREA_KM2 = 1000.0


def wrank(v: NDArray[np.floating], w: NDArray[np.floating]) -> NDArray[np.float64]:
    """Weighted mid-rank percentile of ``v`` (0–1), ties averaged."""
    order = np.argsort(v, kind="mergesort")
    vs, ws = v[order], w[order]
    cum = np.cumsum(ws)
    mid = (cum - ws / 2) / cum[-1]
    # Average tied values.
    _, start, counts = np.unique(vs, return_index=True, return_counts=True)
    for s, c in zip(start, counts, strict=True):
        if c > 1:
            mid[s : s + c] = np.average(mid[s : s + c], weights=ws[s : s + c] + 1e-12)
    out = np.empty_like(mid)
    out[order] = mid
    return out


def wcorr(x: NDArray[np.floating], y: NDArray[np.floating], w: NDArray[np.floating]) -> float:
    """Weighted Pearson correlation."""
    mx, my = np.average(x, weights=w), np.average(y, weights=w)
    cov = np.average((x - mx) * (y - my), weights=w)
    return float(
        cov / np.sqrt(np.average((x - mx) ** 2, weights=w) * np.average((y - my) ** 2, weights=w))
    )


def wspearman(x: NDArray[np.floating], y: NDArray[np.floating], w: NDArray[np.floating]) -> float:
    """Population-weighted Spearman correlation."""
    return wcorr(wrank(x, w), wrank(y, w), w)


def _within(
    v: NDArray[np.floating], group: NDArray[np.object_], w: NDArray[np.floating]
) -> NDArray[np.float64]:
    """Weighted ranks centred within each group (country fixed effect on the rank scale)."""
    r = wrank(v, w)
    df = pd.DataFrame({"r": r, "g": group, "w": w})
    m = (df["r"] * df["w"]).groupby(df["g"]).transform("sum") / df.groupby("g")["w"].transform(
        "sum"
    )
    return (r - m.to_numpy()).astype(np.float64)


def _residual(
    y: NDArray[np.floating], x: NDArray[np.floating], w: NDArray[np.floating]
) -> NDArray[np.float64]:
    """Residual of a weighted linear fit of ``y`` on ``x``."""
    xm, ym = np.average(x, weights=w), np.average(y, weights=w)
    b = np.average((x - xm) * (y - ym), weights=w) / np.average((x - xm) ** 2, weights=w)
    return (y - ym - b * (x - xm)).astype(np.float64)


def unit_table() -> pd.DataFrame:
    """Niva units with population, density and population-weighted Haven scores."""
    base = pd.read_parquet(BASELINE_PATH)
    sc = pd.read_parquet(SCORES_PATH)
    p = load_scoring().default_preset
    scen = load_climate().periods["future"].scenarios
    niva = niva_regions(base)
    pop = base["population"].to_numpy(dtype=np.float64)
    df = niva.units.copy()
    df["population"] = niva.population(pop)
    df["haven_today"] = niva.aggregate(sc[f"{p}__haven_today"].to_numpy(), pop)
    for s in scen:
        p50 = base[f"population_2050_{s}"].to_numpy(dtype=np.float64)
        df[f"haven_{s}"] = niva.aggregate(sc[f"{p}__haven_{s}"].to_numpy(), p50)
        df[f"change_{s}"] = niva.aggregate(sc[f"{p}__change_{s}"].to_numpy(), p50)
    return df


def _fifths(df: pd.DataFrame, col: str) -> pd.DataFrame:
    """Population-weighted fifths of ``col`` (0 = lowest) with migration statistics."""
    d = df.sort_values(col)
    cw = d["population"].cumsum() / d["population"].sum()
    d = d.assign(fifth=np.minimum((cw.to_numpy() * FIFTHS).astype(int), FIFTHS - 1))
    # Persons moving in minus out over 20 years, approximated with today's population.
    d = d.assign(net_persons=d["net_migration"] / 1000 * MIGRATION_YEARS * d["population"])
    rows = []
    for f, g in d.groupby("fifth"):
        rows.append(
            {
                "fifth": int(str(f)) + 1,
                col: float(np.average(g[col], weights=g["population"])),
                "net_migration_rate": float(
                    np.average(g["net_migration"], weights=g["population"])
                ),
                "population_bn": float(g["population"].sum() / 1e9),
                "net_persons_m": float(g["net_persons"].sum() / 1e6),
                "arrivals_m": float(g["net_persons"].clip(lower=0).sum() / 1e6),
                "share_people_in_receiving_units": float(
                    g.loc[g["net_migration"] > 0, "population"].sum() / g["population"].sum()
                ),
            }
        )
    return pd.DataFrame(rows)


def compute(df: pd.DataFrame) -> dict[str, Any]:
    """Association statistics for every scenario."""
    scen = load_climate().periods["future"].scenarios
    labels = {s: v.label for s, v in load_climate().scenarios.items()}
    d = df[
        np.isfinite(df["net_migration"]) & np.isfinite(df["haven_today"]) & (df["population"] > 0)
    ]
    w = d["population"].to_numpy()
    mig = d["net_migration"].to_numpy()
    dens = np.log10(d["population"].to_numpy() / np.maximum(d["area_km2"].to_numpy(), 1.0) + 1)
    iso = d["iso3"].fillna("").to_numpy()
    out: dict[str, Any] = {
        "n_units": len(d),
        "population_bn": float(w.sum() / 1e9),
        "global_mean_rate": float(np.average(mig, weights=w)),
        "global_net_persons_m": float((mig / 1000 * MIGRATION_YEARS * w).sum() / 1e6),
        "scenarios": {},
    }

    def assoc(v: NDArray[np.floating]) -> dict[str, float]:
        mw, vw, dw = _within(mig, iso, w), _within(v, iso, w), _within(dens, iso, w)
        return {
            "rho": wspearman(mig, v, w),
            "rho_within_country": wcorr(mw, vw, w),
            "rho_within_country_density": wcorr(_residual(mw, dw, w), _residual(vw, dw, w), w),
        }

    out["haven_today"] = assoc(d["haven_today"].to_numpy())
    out["density"] = {
        "rho": wspearman(mig, dens, w),
        "rho_within_country": wcorr(_within(mig, iso, w), _within(dens, iso, w), w),
    }
    for s in scen:
        fifths = _fifths(d, f"change_{s}")
        top = d.assign(net_persons=d["net_migration"] / 1000 * MIGRATION_YEARS * d["population"])
        cut = np.quantile(top[f"change_{s}"], 0.2)
        listable = (top[f"change_{s}"] <= cut) & (top["area_km2"] >= MIN_LISTED_AREA_KM2)
        recv = top[listable & (top["net_persons"] > 0)].nlargest(
            12, "net_persons"
        )
        out["scenarios"][s] = {
            "label": labels[s],
            "change": assoc(d[f"change_{s}"].to_numpy()),
            "haven_2050": assoc(d[f"haven_{s}"].to_numpy()),
            "fifths_change": fifths.to_dict("records"),
            "fifths_haven_2050": _fifths(d, f"haven_{s}").to_dict("records"),
            "top_receivers_steep_decline": [
                {
                    "unit": str(r.NAME_2)
                    if isinstance(r.NAME_2, str) and r.NAME_2
                    else str(r.NAME_1),
                    "region": str(r.NAME_1),
                    "country": str(r.Country),
                    "net_migration_rate": float(r.net_migration),
                    "net_persons_m": float(r.net_persons / 1e6),
                    "change": float(getattr(r, f"change_{s}")),
                }
                for r in recv.itertuples()
            ],
        }
    return out


def _bar_figure(f: dict[str, Any], s: str, path: Path) -> Path:
    """Net migration rate by population-weighted fifth of projected Haven change."""
    rows = f["scenarios"][s]["fifths_change"]
    label = f["scenarios"][s]["label"]
    fig, ax = plt.subplots(figsize=(7.6, 4.2), dpi=150)
    x = np.arange(len(rows))
    vals = [r["net_migration_rate"] for r in rows]
    colors = [MIGRATION[7] if v >= 0 else MIGRATION[1] for v in vals]
    ax.bar(x, vals, width=0.62, color=colors, edgecolor="white", linewidth=2)
    ax.axhline(0, color=INK, linewidth=0.8)
    for i, v in enumerate(vals):
        ax.text(
            i,
            v + (0.08 if v >= 0 else -0.08),
            f"{v:+.1f}",
            ha="center",
            va="bottom" if v >= 0 else "top",
            fontsize=9,
            color=INK,
        )
    names = [
        f"{'Steepest decline' if i == 0 else 'Mildest change' if i == len(rows) - 1 else ''}\n"
        f"{r[f'change_{s}'] * 100:+.1f} points"
        for i, r in enumerate(rows)
    ]
    ax.set_xticks(x, names, fontsize=8.5, color=INK)
    ax.set_ylabel("Net migration 2000–2019\n(per 1,000 residents per year)", fontsize=9, color=INK)
    ax.tick_params(axis="y", labelsize=8, colors=MUTED)
    ax.grid(axis="y", color=HAIR, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(HAIR)
    ax.set_title(
        f"Where people moved, by how much the climate will change ({label})",
        loc="left",
        fontsize=11,
        color=INK,
        fontweight="bold",
    )
    ax.text(
        0,
        1.02,
        "World population split into fifths by projected Haven change to 2041–2060 "
        "(each bar ≈ 1.5 bn people); population-weighted mean net migration.",
        transform=ax.transAxes,
        fontsize=7.5,
        color=MUTED,
    )
    fig.text(0.01, -0.02, SOURCE, fontsize=6.5, color=MUTED)
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def write_figures(f: dict[str, Any]) -> list[Path]:
    """Bar charts per scenario and a world map of net migration on the H3 cells."""
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    paths = [
        _bar_figure(f, s, FIGURES_DIR / f"migration_by_change_{s}.png") for s in f["scenarios"]
    ]
    cells = pd.read_parquet(MIGRATION_CELLS_PATH)
    v = cells["net_migration"].to_numpy(dtype=np.float64)
    k = float(np.nanpercentile(np.abs(v), 98))
    # Symmetric log transform, as in the web app.
    t = np.sign(v) * np.log1p(np.abs(v)) / np.log1p(k)
    paths.append(
        hex_map(
            cells["h3"].to_numpy(),
            t,
            title="Net migration 2000–2019",
            units=f"per 1,000 residents per year (log scale; ±{k:.0f} at the ends)",
            path=FIGURES_DIR / "migration_2000_2019.png",
            cmap=cmap("migration"),
            vmin=-1.0,
            vmax=1.0,
            diverging=True,
            subtitle=(
                "Brown: more people left than arrived. Teal: more arrived than left. "
                "Niva et al. (2023)."
            ),
            source=SOURCE,
        )
    )
    return paths


def _p(v: float) -> str:
    return f"{v:+.2f}"


def render(f: dict[str, Any]) -> str:
    """Markdown report."""
    sids = list(f["scenarios"])
    a = f["scenarios"][sids[0]]
    lines = [
        "# Do people move towards better climates?",
        "",
        "*Generated by `haven migration` from observed net migration 2000–2019 (Niva et al. 2023, "
        "CC BY 4.0) and the Haven scores (Balanced weighting). Associations only, not causes.*",
        "",
        "## Data and method",
        "",
        f"* **Migration:** mean annual net migration 2000–2019 for {f['n_units']:,} admin-2 units "
        f"covering {f['population_bn']:.2f} bn people (admin-1 or national where finer data are "
        "missing). Net migration is population change minus births plus deaths, so it counts "
        "international and internal moves together.",
        "* **Climate:** each unit gets the population-weighted mean Haven score of the H3 cells it "
        "overlaps (cells split by the share of their people living in the unit).",
        f"* **Check:** the population-weighted global mean rate is {f['global_mean_rate']:+.2f} "
        f"per 1,000 a year, or {f['global_net_persons_m']:+.0f} M net persons over 20 years. "
        "Worldwide, moves in and out balance, so this residual measures how far our unit "
        "populations (HRSL / ISIMIP on the 5′ grid) depart from those behind the migration "
        "rates; read the person counts below with that margin in mind.",
        "* **Statistics:** population-weighted Spearman correlations; *within country* compares "
        "units with others in the same country (country fixed effect on the rank scale); "
        "*+ density* also removes a linear effect of log population density, the usual "
        "urbanisation signal.",
        "",
        "## Results",
        "",
        "| Comparison | ρ (all units) | ρ within country | ρ within country, density removed |",
        "|---|---:|---:|---:|",
        f"| Net migration vs Haven today | {_p(f['haven_today']['rho'])} | "
        f"{_p(f['haven_today']['rho_within_country'])} | "
        f"{_p(f['haven_today']['rho_within_country_density'])} |",
    ]
    for s in sids:
        c = f["scenarios"][s]
        for key, name in (("change", "Haven change"), ("haven_2050", "Haven 2050")):
            r = c[key]
            lines.append(
                f"| Net migration vs {name} ({c['label']}) | {_p(r['rho'])} | "
                f"{_p(r['rho_within_country'])} | {_p(r['rho_within_country_density'])} |"
            )
    lines += [
        f"| Net migration vs log population density | {_p(f['density']['rho'])} | "
        f"{_p(f['density']['rho_within_country'])} | – |",
        "",
        f"### By projected change ({a['label']})",
        "",
        "| Fifth of world population | Haven change (points) | Net migration (‰/yr) | "
        "Net persons 2000–2019 (M) | Arrivals in receiving units (M) | People in receiving units |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    tag = {1: " (steepest decline)", FIFTHS: " (mildest change)"}
    for r in a["fifths_change"]:
        lines.append(
            f"| {r['fifth']}{tag.get(r['fifth'], '')} "
            f"| {r[f'change_{sids[0]}'] * 100:+.1f} | {r['net_migration_rate']:+.2f} | "
            f"{r['net_persons_m']:+.1f} | {r['arrivals_m']:.0f} | "
            f"{100 * r['share_people_in_receiving_units']:.0f} % |"
        )
    lines += [
        "",
        "Persons are approximate: rate × 20 years × today's population, which overstates "
        "fast-growing units.",
        "",
        f"![Net migration by fifth of projected change](figures/migration_by_change_{sids[0]}.png)",
        "",
        f"### Largest destinations among the fastest-declining fifth ({a['label']})",
        "",
        f"Units of at least {MIN_LISTED_AREA_KM2:,.0f} km² only: smaller units (often fast-growing "
        "suburbs) can be assigned far too many people by the ~1 km population grids, which "
        "would inflate their person counts.",
        "",
        "| Unit | Country | Net migration (‰/yr) | ≈ Net persons 2000–2019 (M) | Haven change |",
        "|---|---|---:|---:|---:|",
    ]
    for r in a["top_receivers_steep_decline"][:10]:
        unit = r["unit"] if r["unit"] == r["region"] else f"{r['unit']}, {r['region']}"
        lines.append(
            f"| {unit} | {r['country']} | {r['net_migration_rate']:+.1f} | "
            f"{r['net_persons_m']:.2f} | {r['change'] * 100:+.1f} |"
        )
    lines += [
        "",
        "![Net migration 2000–2019](figures/migration_2000_2019.png)",
        "",
        "## Limitations",
        "",
        "* The migration data end in 2019 and are partly modelled: national and sub-national birth "
        "and death rates are downscaled, and net migration is the residual of population change.",
        "* Associations across places mix many drivers (jobs, cities, conflict, policy); none of "
        "these numbers says that climate does or does not cause migration.",
        "* Haven change is a projection for 2041–2060 under each scenario; past movers did not "
        "know it. The analysis asks where flows are heading, not why.",
        "* Admin-2 units vary in size by orders of magnitude; population weights keep large "
        "rural units from dominating, but small urban units inherit their surrounding cells' "
        "climate (the climate data resolve ~25 km).",
        "",
    ]
    return "\n".join(lines)


def run_migration() -> dict[str, Any]:
    """Compute, write the summary, unit table, figures and docs/migration.md."""
    df = unit_table()
    f = compute(df)
    SUMMARY_PATH.write_text(json.dumps(f, indent=1, ensure_ascii=False))
    keep = [
        "Country",
        "iso3",
        "NAME_1",
        "NAME_2",
        "GID_2",
        "net_migration",
        "population",
        "haven_today",
    ]
    cols = keep + [c for c in df.columns if c.startswith(("haven_ssp", "change_"))]
    df[cols].to_csv(UNITS_PATH, index=False, float_format="%.4f")
    write_figures(f)
    DOC_PATH.write_text(render(f))
    log.info("migration analysis written: %s", DOC_PATH)
    return f
