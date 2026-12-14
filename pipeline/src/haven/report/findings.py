"""Key numbers and a findings summary, computed from the processed tables.

Writes ``data/processed/findings.json`` (all numbers), ``docs/findings.md`` and the HTML fragment
the web app's About page shows (``web/public/data/findings.html``). Sentences are templates
filled with computed values, so the text never drifts from the data.
"""

from __future__ import annotations

import html
import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from haven.analogs.match import ANALOGS_PATH
from haven.config import load_climate, load_indicators
from haven.paths import DOCS_DIR, PROCESSED_DIR, WEB_DATA_DIR
from haven.score.model import load_scoring
from haven.score.pipeline import RANKINGS_DIR, SCORES_PATH
from haven.tables import BASELINE_PATH
from haven.validate.era5 import VALIDATION_PATH
from haven.validate.uncertainty import UNCERTAINTY_PATH

log = logging.getLogger(__name__)

FINDINGS_JSON = PROCESSED_DIR / "findings.json"
BANDS = [
    ("tropics (< 23.5°)", 0.0, 23.5),
    ("subtropics (23.5–40°)", 23.5, 40.0),
    ("mid-latitudes (40–60°)", 40.0, 60.0),
    ("high latitudes (> 60°)", 60.0, 91.0),
]


def _wmean(v: np.ndarray, w: np.ndarray) -> float:
    ok = np.isfinite(v) & (w > 0)
    return float(np.sum(v[ok] * w[ok]) / np.sum(w[ok])) if ok.any() else float("nan")


def _wshare(mask: np.ndarray, w: np.ndarray, valid: np.ndarray) -> float:
    ok = valid & (w > 0)
    return float(np.sum(w[ok & mask]) / np.sum(w[ok]))


def _wquantile(v: np.ndarray, w: np.ndarray, q: float) -> float:
    ok = np.isfinite(v) & (w > 0)
    o = np.argsort(v[ok])
    cw = np.cumsum(w[ok][o])
    return float(v[ok][o][np.searchsorted(cw, q * cw[-1])])


def compute_findings() -> dict[str, Any]:
    base = pd.read_parquet(
        BASELINE_PATH, columns=["h3", "lat", "population", "country", "place", "place_country"]
    )
    sc = pd.read_parquet(SCORES_PATH)
    unc = pd.read_parquet(UNCERTAINTY_PATH)
    ana = pd.read_parquet(ANALOGS_PATH)
    cfg = load_scoring()
    ccfg = load_climate()
    p = cfg.default_preset
    pop = base["population"].fillna(0).to_numpy(np.float64)
    alat = np.abs(base["lat"].to_numpy())
    n_models = len(ccfg.models)
    out: dict[str, Any] = {
        "preset": p,
        "preset_label": cfg.presets[p].label,
        "n_cells": len(base),
        "population_total": float(pop.sum()),
        "models": ccfg.model_names,
        "scenarios": {},
    }
    for s in ccfg.periods["future"].scenarios:
        ch = sc[f"{p}__change_{s}"].to_numpy()
        comb = sc[f"{p}__combined_{s}"].to_numpy()
        valid = np.isfinite(ch)
        agree = unc[f"model_change_agree__{s}"].to_numpy()
        top10 = comb >= np.nanquantile(comb, 1 - cfg.rankings.top_share)
        mtop = unc[f"model_top10_share__{s}"].to_numpy()
        wtop = unc[f"weight_top10_share__{s}"].to_numpy()
        km = ana[f"analog_km__{s}"].to_numpy()
        dlat = ana[f"analog_dlat__{s}"].to_numpy() * np.sign(base["lat"].to_numpy())
        novel = ana[f"analog_novel__{s}"].to_numpy().astype(bool)

        def strip(col: str, suffix: str = f"_{s}") -> str:
            return col.replace(suffix, "")

        countries = pd.read_csv(RANKINGS_DIR / f"{p}__{s}__countries.csv")
        cells = pd.read_csv(RANKINGS_DIR / f"{p}__{s}__cells.csv")
        cty_change = countries.sort_values(f"change_{s}")
        d: dict[str, Any] = {
            "label": ccfg.scenarios[s].label,
            "pop_share_declining": _wshare(ch < 0, pop, valid),
            "pop_share_improving": _wshare(ch > 0, pop, valid),
            "pop_mean_change": _wmean(ch, pop),
            "area_share_declining": float(np.mean(ch[valid] < 0)),
            "bands": [
                {
                    "band": name,
                    "pop_mean_change": _wmean(
                        ch[(alat >= lo) & (alat < hi)], pop[(alat >= lo) & (alat < hi)]
                    ),
                    "pop_share_declining": _wshare(
                        (ch < 0)[(alat >= lo) & (alat < hi)],
                        pop[(alat >= lo) & (alat < hi)],
                        valid[(alat >= lo) & (alat < hi)],
                    ),
                    "population": float(pop[(alat >= lo) & (alat < hi)].sum()),
                }
                for name, lo, hi in BANDS
            ],
            "pop_share_high_confidence": _wshare(agree >= 7 / n_models - 1e-9, pop, valid),
            "top_countries": countries.head(10)[
                [
                    "country",
                    f"combined_{s}",
                    f"haven_{s}",
                    "haven_today",
                    f"change_{s}",
                    "population",
                ]
            ]
            .rename(columns=strip)
            .to_dict("records"),
            "top_places": cells.head(10)[
                ["place", "place_country", "country", f"combined_{s}", "haven_today", f"haven_{s}"]
            ]
            .rename(columns=strip)
            .to_dict("records"),
            "largest_country_declines": cty_change.head(5)[["country", f"change_{s}", "population"]]
            .rename(columns=strip)
            .to_dict("records"),
            "top10_robust_models": float(np.mean(mtop[top10] >= 7 / n_models - 1e-9)),
            "top10_robust_weights": float(np.mean(wtop[top10] >= 0.9)),
            "top10_any_model_drop": float(np.mean(mtop[top10] < 1 - 1e-9)),
            "analogue_median_km_pop": _wquantile(km, pop, 0.5),
            "analogue_share_equatorward_pop": _wshare(dlat < -0.5, pop, np.isfinite(dlat)),
            "novel_pop_share": _wshare(novel, pop, np.isfinite(km)),
            "novel_area_share": float(np.mean(novel[np.isfinite(km)])),
            "novel_tropics_share": float(np.mean(alat[novel] < 23.5)) if novel.any() else 0.0,
        }
        out["scenarios"][s] = d
    scen_ids = ccfg.periods["future"].scenarios
    s1, s2 = scen_ids[0], scen_ids[-1]
    c1 = sc[f"{p}__change_{s1}"].to_numpy()
    c2 = sc[f"{p}__change_{s2}"].to_numpy()
    ok = np.isfinite(c1) & np.isfinite(c2)
    out["scenario_change_corr"] = float(np.corrcoef(c1[ok], c2[ok])[0, 1])
    out["scenario_change_ratio"] = float(
        np.nanmedian(np.abs(c2[ok])) / np.nanmedian(np.abs(c1[ok]))
    )
    val = pd.read_csv(VALIDATION_PATH)
    out["validation"] = val[val["region"] == "global"].to_dict("records")
    corr = pd.read_csv(PROCESSED_DIR / "indicator_correlation.csv", index_col=0)
    names = {i.id: i.name for i in load_indicators().indicators}
    rho = corr.to_numpy()
    pairs = [
        (abs(rho[i, j]), corr.index[i], corr.columns[j], rho[i, j])
        for i in range(len(corr))
        for j in range(i + 1, len(corr))
    ]
    pairs.sort(reverse=True)
    out["top_correlations"] = [
        {"a": names[a], "b": names[b], "rho": float(r)} for _, a, b, r in pairs[:3]
    ]
    return out


def _pct(x: float) -> str:
    return "less than 1 %" if 0 < x < 0.005 else f"{100 * x:.0f} %"


def _pts(x: float) -> str:
    v = 100 * x
    return f"{'+' if v > 0 else '−' if v < 0 else ''}{abs(v):.1f}"


def _place(r: dict[str, Any]) -> str:
    if isinstance(r.get("place"), str):
        return f"{r['place']} ({r['place_country']})"
    return str(r["country"])


def render(f: dict[str, Any]) -> list[tuple[str, str]]:
    """(heading, paragraph) pairs; paragraphs are plain text with **bold** markers."""
    sids = list(f["scenarios"])
    a, b = f["scenarios"][sids[0]], f["scenarios"][sids[-1]]
    shares = [
        f"{_pct(f['scenarios'][s]['pop_share_declining'])} ({f['scenarios'][s]['label']})"
        for s in sids
    ]
    shares_text = ", ".join(shares[:-1]) + " and " + shares[-1] if len(shares) > 1 else shares[0]
    top_c = ", ".join(r["country"] for r in a["top_countries"][:5])
    top_p = ", ".join(_place(r) for r in a["top_places"][:5])
    bands = "; ".join(f"{x['band']} {_pts(x['pop_mean_change'])} points" for x in a["bands"])
    dec = ", ".join(
        f"{r['country']} ({_pts(r['change'])})" for r in a["largest_country_declines"][:5]
    )
    val = {v["indicator"]: v for v in f["validation"]}
    best = max(a["bands"], key=lambda x: x["pop_mean_change"])
    worst = min(a["bands"], key=lambda x: x["pop_mean_change"])
    robust = min(a["top10_robust_models"], a["top10_robust_weights"])
    novel_text = (
        f"{_pct(a['novel_pop_share']).capitalize()} of people ({_pct(b['novel_pop_share'])} under "
        f"{b['label']}) face a 2050 climate that has no close match anywhere on land today; "
        f"novel climates cover {_pct(a['novel_area_share'])} of habitable land "
        f"({_pct(b['novel_area_share'])}), and {_pct(a['novel_tropics_share'])} of those "
        f"cells are in the tropics."
    )
    verdict = (
        "so the top of the ranking is robust to model choice and weights"
        if robust >= 0.6
        else "so individual top places depend noticeably on model choice or weights and single "
        "cells should be read with care"
    )
    tc = f["top_correlations"][0]
    return [
        (
            "Where the climate stays most liveable",
            f"Under {a['label']} with the **{f['preset_label']}** weighting, the countries with "
            f"the "
            f"highest population-weighted Combined score are **{top_c}**. The best-scoring "
            f"populated places are {top_p}.",
        ),
        (
            "Most people live where the climate gets worse"
            if a["pop_share_declining"] > 0.5
            else "Most people live where the climate holds or improves",
            f"Share of the world's population living in cells whose Haven score falls by "
            f"2041–2060: **{shares_text}**. "
            f"Population-weighted change by latitude ({a['label']}): {bands}; the "
            f"{best['band']} fare best and the {worst['band']} worst. "
            f"The largest national declines: {dec}.",
        ),
        (
            "How sure can we be?",
            f"For {_pct(a['pop_share_high_confidence'])} of people, at least 7 of the 8 models "
            f"agree on the direction of their Haven change. Of the cells in the global top 10 %, "
            f"{_pct(a['top10_robust_models'])} stay there under at least 7 of 8 individual "
            f"models, and {_pct(a['top10_robust_weights'])} stay there in at least 90 % of "
            f"1,000 random weightings, {verdict}. By 2050 the scenario changes the size of the "
            f"shift more than its pattern: the change patterns "
            f"of {a['label']} and {b['label']} correlate at r = "
            f"{f['scenario_change_corr']:.2f}, and "
            f"{b['label']} changes are {f['scenario_change_ratio']:.1f}× as large (median).",
        ),
        (
            "Climates on the move",
            f"For half of the world's population, the present-day place whose climate best "
            f"matches their own 2050 climate ({a['label']}) is more than "
            f"**{a['analogue_median_km_pop']:,.0f} km away**, and for "
            f"{_pct(a['analogue_share_equatorward_pop'])} it lies towards the equator. "
            + novel_text,
        ),
        (
            "Checks",
            f"The bias-adjusted model baseline reproduces ERA5 reanalysis well at large scale: "
            f"mean temperature r = {val['mean_temp']['pearson_r']:.2f} (bias "
            f"{val['mean_temp']['bias']:+.1f} °C), hot days r = "
            f"{val['hot_days']['pearson_r']:.2f}, "
            f"frost days r = {val['frost_days']['pearson_r']:.2f}, annual precipitation r = "
            f"{val['annual_precip']['pearson_r']:.2f}. The most redundant indicator pair is "
            f"{tc['a']} and {tc['b']} (Spearman ρ = {tc['rho']:.2f}).",
        ),
    ]


def _html(text: str) -> str:
    parts = html.escape(text).split("**")
    return "".join(f"<strong>{t}</strong>" if i % 2 else t for i, t in enumerate(parts))


def write_findings(
    md_path: Path = DOCS_DIR / "findings.md", html_path: Path = WEB_DATA_DIR / "findings.html"
) -> dict[str, Any]:
    f = compute_findings()
    FINDINGS_JSON.write_text(json.dumps(f, indent=1, default=float))
    sections = render(f)
    md = ["# Key findings", "", "*Generated by `haven docs` from the processed tables.*", ""]
    for h, t in sections:
        md += [f"## {h}", "", t, ""]
    md_path.write_text("\n".join(md))
    html_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text(
        "\n".join(f"<h3>{html.escape(h)}</h3>\n<p>{_html(t)}</p>" for h, t in sections) + "\n"
    )
    log.info("findings written: %s, %s", md_path, html_path)
    return f
