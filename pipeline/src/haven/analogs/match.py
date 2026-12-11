"""Standardised nearest-neighbour climate analogues (cf. Fitzpatrick & Dunn 2019, Nat. Commun.).

Each cell's climate is summarised by five features computed from its 12 monthly mean temperatures
and 12 monthly precipitation totals:

* annual mean temperature, warmest-month and coldest-month mean temperature (°C),
* log annual precipitation (log mm), and precipitation seasonality (coefficient of variation of
  monthly totals).

Features are standardised by their standard deviation across present-day habitable cells, so one
unit is "one global standard deviation". For every cell the 2050 feature vector is matched to the
nearest present-day vector among *candidate* cells (populated cells, so the analogue is a place
people live). The matching distance is compared with the typical distance between present-day
climates: if it exceeds the 99th percentile of present-day nearest-neighbour distances, the cell's
2050 climate has **no good analogue today** (a novel climate, Williams & Jackson 2007).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from sklearn.neighbors import KDTree

from haven.config import load_climate
from haven.paths import PROCESSED_DIR
from haven.tables import BASELINE_PATH, CLIMATE_PATH

log = logging.getLogger(__name__)

ANALOGS_PATH: Path = PROCESSED_DIR / "h3_r4_analogs.parquet"
FEATURES = ["t_annual", "t_warmest", "t_coldest", "log_p_annual", "p_seasonality"]
CANDIDATE_MIN_POP = 10_000
NOVELTY_QUANTILE = 0.99
EARTH_KM = 6371.0088
Array = NDArray[np.float64]


def climate_features(t_monthly: Array, p_monthly: Array) -> Array:
    """Five analogue features from ``(n, 12)`` monthly temperature (°C) and precipitation (mm)."""
    p = np.clip(p_monthly, 0.0, None)
    p_ann = p.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        cv = np.where(p_ann > 0, p.std(axis=1) / p.mean(axis=1), 0.0)
    return np.column_stack(
        [t_monthly.mean(axis=1), t_monthly.max(axis=1), t_monthly.min(axis=1), np.log1p(p_ann), cv]
    )


@dataclass(frozen=True)
class AnalogResult:
    """Analogue index, standardised distance and novelty flag for each query."""

    index: NDArray[np.int64]
    distance: Array
    novel: NDArray[np.bool_]
    threshold: float


def match_analogs(
    present: Array, future: Array, candidates: NDArray[np.bool_], quantile: float = NOVELTY_QUANTILE
) -> AnalogResult:
    """Nearest present-day candidate for each future vector, in standardised feature space."""
    ok_present = np.isfinite(present).all(axis=1)
    sd = present[ok_present].std(axis=0)
    sd[sd == 0] = 1.0
    zp = present / sd
    zf = future / sd
    cand = np.nonzero(candidates & ok_present)[0]
    tree = KDTree(zp[cand])
    # Novelty threshold from present-day nearest-neighbour distances (excluding self-matches).
    d_ref, _ = tree.query(zp[cand], k=2)
    threshold = float(np.quantile(d_ref[:, 1], quantile))
    out_idx = np.full(len(future), -1, dtype=np.int64)
    out_dist = np.full(len(future), np.nan)
    ok_future = np.isfinite(zf).all(axis=1)
    d, i = tree.query(zf[ok_future], k=1)
    out_idx[ok_future] = cand[i[:, 0]]
    out_dist[ok_future] = d[:, 0]
    return AnalogResult(out_idx, out_dist, out_dist > threshold, threshold)


def great_circle_km(lat1: Array, lon1: Array, lat2: Array, lon2: Array) -> Array:
    """Haversine distance (km)."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dlat, dlon = p2 - p1, np.radians(lon2 - lon1)
    a = np.sin(dlat / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dlon / 2) ** 2
    return np.asarray(2 * EARTH_KM * np.arcsin(np.sqrt(a)))


def run_analogs() -> pd.DataFrame:
    """Compute analogues for every habitable cell and scenario; write ``h3_r4_analogs.parquet``."""
    base = pd.read_parquet(BASELINE_PATH)
    clim = pd.read_parquet(CLIMATE_PATH)
    if not (base["h3"].to_numpy() == clim["h3"].to_numpy()).all():
        raise ValueError("baseline and climate tables are not aligned")
    months = range(1, 13)

    def feats(suffix: str) -> Array:
        t = clim[[f"tmean_m{m:02d}__{suffix}" for m in months]].to_numpy()
        p = clim[[f"pr_m{m:02d}__{suffix}" for m in months]].to_numpy()
        return climate_features(t, p)

    present = feats("base")
    candidates = base["population"].fillna(0).to_numpy() >= CANDIDATE_MIN_POP
    out = pd.DataFrame({"h3": base["h3"]})
    for k, f in enumerate(FEATURES):
        out[f"{f}__base"] = present[:, k]
    lat, lon = base["lat"].to_numpy(), base["lon"].to_numpy()
    for s in load_climate().periods["future"].scenarios:
        fut = feats(s)
        r = match_analogs(present, fut, candidates)
        ok = r.index >= 0
        idx = np.where(ok, r.index, 0)
        h3_ids = base["h3"].to_numpy().astype(object)
        out[f"analog__{s}"] = pd.Series(h3_ids[idx]).where(ok, None)
        out[f"analog_dist__{s}"] = r.distance
        out[f"analog_novel__{s}"] = r.novel
        out[f"analog_km__{s}"] = np.where(ok, great_circle_km(lat, lon, lat[idx], lon[idx]), np.nan)
        out[f"analog_dlat__{s}"] = np.where(ok, lat[idx] - lat, np.nan)
        for k, f in enumerate(FEATURES):
            out[f"{f}__{s}"] = fut[:, k]
        log.info(
            "analogues %s: novelty threshold %.2f SD, %.1f%% of cells novel",
            s,
            r.threshold,
            100 * np.nanmean(r.novel[ok]),
        )
    out.to_parquet(ANALOGS_PATH, index=False)
    return out


__all__ = ["match_analogs", "run_analogs"]
