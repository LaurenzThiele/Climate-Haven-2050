"""Methodology and README figures (``docs/figures``), drawn with the web app's colour ramps."""

from __future__ import annotations

import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from haven.analogs.match import ANALOGS_PATH
from haven.config import load_climate, load_indicators
from haven.paths import FIGURES_DIR, PROCESSED_DIR
from haven.report.palette import cmap
from haven.score.model import load_scoring
from haven.score.pipeline import SCORES_PATH
from haven.tables import BASELINE_PATH
from haven.validate.era5 import VALIDATION_CELLS_PATH
from haven.validate.maps import hex_map
from haven.validate.uncertainty import UNCERTAINTY_PATH

log = logging.getLogger(__name__)

SOURCE = (
    "Climate Haven 2050 · NEX-GDDP-CMIP6 (8 models), WRI Aqueduct 4.0, ISIMIP3b, FAO GAEZ v4, "
    "IPCC AR6 sea level, GTSM, Copernicus DEM"
)
INK = "#191919"
MUTED = "#666666"
HAIR = "#e7e7e7"


def _labels() -> dict[str, str]:
    return {s: v.label for s, v in load_climate().scenarios.items()}


def score_maps(out: Path = FIGURES_DIR) -> list[Path]:
    """Haven today / 2050, Change, Confidence, rank stability and analogue-shift maps."""
    base = pd.read_parquet(BASELINE_PATH, columns=["h3", "lat"])
    sc = pd.read_parquet(SCORES_PATH)
    unc = pd.read_parquet(UNCERTAINTY_PATH)
    ana = pd.read_parquet(ANALOGS_PATH)
    cfg = load_scoring()
    p = cfg.default_preset
    lab = _labels()
    cells = base["h3"].to_numpy()
    paths: list[Path] = []
    today = sc[f"{p}__haven_today"].to_numpy() * 100
    for s in lab:
        fut = sc[f"{p}__haven_{s}"].to_numpy() * 100
        both = np.concatenate([today, fut])
        lo, hi = np.nanpercentile(both, [1, 99])
        if s == next(iter(lab)):
            paths.append(
                hex_map(
                    cells,
                    today,
                    title="Haven score today (1995–2014)",
                    subtitle=f"Preset “{cfg.presets[p].label}”. Higher = more liveable climate.",
                    units="Haven score (0–100, pooled percentile scale)",
                    path=out / "haven_today.png",
                    cmap=cmap("haven"),
                    vmin=lo,
                    vmax=hi,
                    source=SOURCE,
                )
            )
        paths.append(
            hex_map(
                cells,
                fut,
                title=f"Haven score 2041–2060, {lab[s]}",
                subtitle=f"Preset “{cfg.presets[p].label}”; same scale as today.",
                units="Haven score (0–100)",
                path=out / f"haven_2050_{s}.png",
                cmap=cmap("haven"),
                vmin=lo,
                vmax=hi,
                source=SOURCE,
            )
        )
        ch = sc[f"{p}__change_{s}"].to_numpy() * 100
        m = float(np.nanpercentile(np.abs(ch), 98))
        paths.append(
            hex_map(
                cells,
                ch,
                title=f"Change in Haven score to 2041–2060, {lab[s]}",
                subtitle="Red = less liveable, blue = more liveable (ensemble median).",
                units="Change (score points)",
                path=out / f"change_{s}.png",
                cmap=cmap("diverging"),
                vmin=-m,
                vmax=m,
                diverging=True,
                source=SOURCE,
            )
        )
        paths.append(
            hex_map(
                cells,
                unc[f"model_change_agree__{s}"].to_numpy() * 100,
                title=f"Confidence: model agreement on the direction of change, {lab[s]}",
                subtitle="Share of the 8 models whose Haven change has the ensemble-median sign.",
                units="Models agreeing (%)",
                path=out / f"confidence_{s}.png",
                cmap=cmap("confidence"),
                vmin=50,
                vmax=100,
                source=SOURCE,
            )
        )
        paths.append(
            hex_map(
                cells,
                unc[f"model_top10_share__{s}"].to_numpy() * 100,
                title=f"Rank stability: models placing a cell in the global top 10 %, {lab[s]}",
                subtitle="Combined score recomputed with each model's own 2050 climate.",
                units="Models (%)",
                path=out / f"rank_stability_{s}.png",
                cmap=cmap("haven"),
                vmin=0,
                vmax=100,
                source=SOURCE,
            )
        )
        dlat = ana[f"analog_dlat__{s}"].to_numpy()
        poleward = dlat * np.sign(base["lat"].to_numpy())
        paths.append(
            hex_map(
                cells,
                poleward,
                title=f"Where the present-day analogue of each 2050 climate lies, {lab[s]}",
                subtitle="Analogue latitude shift: red = towards the equator, blue = poleward.",
                units="Latitude shift of the analogue (degrees)",
                path=out / f"analogue_shift_{s}.png",
                cmap=cmap("diverging"),
                vmin=-10,
                vmax=10,
                diverging=True,
                source=SOURCE,
            )
        )
    return paths


def validation_maps(out: Path = FIGURES_DIR) -> list[Path]:
    """Bias of the bias-adjusted model baseline against ERA5."""
    v = pd.read_parquet(VALIDATION_CELLS_PATH)
    cells = v["h3"].to_numpy()
    reg = load_indicators()
    paths = []
    for ind, unit in (("hot_days", "days/yr"), ("mean_temp", "°C")):
        d = v[f"{ind}__diff"].to_numpy()
        m = float(np.nanpercentile(np.abs(d), 98))
        paths.append(
            hex_map(
                cells,
                d,
                title=f"Baseline bias vs ERA5: {reg.by_id(ind).name}",
                subtitle="NEX-GDDP-CMIP6 ensemble median minus ERA5 (WeatherBench2, 1.5°), "
                "1995–2014 sampled years. Blue = model lower.",
                units=f"Difference ({unit})",
                path=out / f"validation_{ind}.png",
                cmap=cmap("diverging").reversed(),
                vmin=-m,
                vmax=m,
                diverging=True,
                source="ERA5: Hersbach et al. (2020), via Google WeatherBench2",
            )
        )
    return paths


def correlation_figure(out: Path = FIGURES_DIR) -> Path:
    """Spearman correlation heat map between indicators (redundancy check)."""
    corr = pd.read_csv(PROCESSED_DIR / "indicator_correlation.csv", index_col=0)
    names = {i.id: i.name.split(" (")[0] for i in load_indicators().indicators}
    fig, ax = plt.subplots(figsize=(8.2, 7), dpi=150)
    im = ax.imshow(corr.to_numpy(), cmap=cmap("diverging"), vmin=-1, vmax=1)
    labels = [names.get(c, c) for c in corr.columns]
    ax.set_xticks(range(len(labels)), labels, rotation=55, ha="right", fontsize=8, color=INK)
    ax.set_yticks(range(len(labels)), labels, fontsize=8, color=INK)
    rho = corr.to_numpy()
    for i in range(len(labels)):
        for j in range(len(labels)):
            v = rho[i, j]
            if i != j and abs(v) >= 0.7:
                ax.text(
                    j,
                    i,
                    f"{v:.2f}",
                    ha="center",
                    va="center",
                    fontsize=6.5,
                    color="white" if abs(v) > 0.8 else INK,
                )
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_title(
        "Indicator redundancy: Spearman correlation across habitable cells (baseline)",
        loc="left",
        fontsize=11,
        color=INK,
        fontweight="bold",
    )
    ax.text(
        0,
        1.01,
        "Pairs with |ρ| ≥ 0.7 are labelled.",
        transform=ax.transAxes,
        fontsize=8,
        color=MUTED,
    )
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=8, colors=INK)
    path = out / "indicator_correlation.png"
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def write_figures(out: Path = FIGURES_DIR) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = [*score_maps(out), *validation_maps(out), correlation_figure(out)]
    log.info("wrote %d figures to %s", len(paths), out)
    return paths
