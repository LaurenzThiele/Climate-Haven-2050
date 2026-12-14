"""Assemble the per-cell indicator tables from the registry.

Outputs (habitable cells only, keyed by H3 id):

* ``h3_r4_baseline.parquet`` — context (location, population, country, region, nearest place)
  and the baseline value ``{id}__base`` of every indicator.
* ``h3_r4_future.parquet`` — for each indicator and scenario: central 2050 value ``__p50``, range
  ``__lo``/``__hi`` (10th/90th ensemble percentiles; 17th/83rd for AR6 sea level), median change
  ``__delta`` and model sign agreement ``__agree`` (NaN where a single projection exists).
* ``h3_r4_future_models.parquet`` — per-model 2050 values of NEX indicators (for rank stability).
* ``h3_r4_climate.parquet`` — ensemble baseline and 2050 values of the monthly climate variables
  used for climate analogues.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from haven.config import IndicatorSpec, load_climate, load_indicators
from haven.ensemble.delta import EnsembleResult, ensemble_stats
from haven.ensemble.nex_h3 import all_climatologies, available_models
from haven.grid.build import load_grid
from haven.paths import PROCESSED_DIR

log = logging.getLogger(__name__)

BASELINE_PATH: Path = PROCESSED_DIR / "h3_r4_baseline.parquet"
FUTURE_PATH: Path = PROCESSED_DIR / "h3_r4_future.parquet"
MODELS_PATH: Path = PROCESSED_DIR / "h3_r4_future_models.parquet"
CLIMATE_PATH: Path = PROCESSED_DIR / "h3_r4_climate.parquet"
ANALOG_VARS = [f"tmean_m{m:02d}" for m in range(1, 13)] + [f"pr_m{m:02d}" for m in range(1, 13)]
# Changes smaller than this (in indicator units) count as "no change" for sign agreement.
# Burned share (%/yr) below which a fire member's relative change counts as "no change".
MIN_BURNED = 0.1
AGREE_TOL = {"days/yr": 0.5, "nights/yr": 0.5, "days": 0.5, "°C": 0.05, "mm": 1.0, "mm/yr": 5.0}


def _bounds(ind: IndicatorSpec) -> tuple[float | None, float | None]:
    return (ind.bounds[0], ind.bounds[1]) if ind.bounds else (None, None)


def _put(cols: dict[str, NDArray[np.float64]], ident: str, scen: str, r: EnsembleResult) -> None:
    cols[f"{ident}__{scen}__p50"] = r.future_p50
    cols[f"{ident}__{scen}__lo"] = r.future_p10
    cols[f"{ident}__{scen}__hi"] = r.future_p90
    cols[f"{ident}__{scen}__delta"] = r.delta_p50
    cols[f"{ident}__{scen}__agree"] = r.agreement


class TableBuilder:
    """Collects baseline and future columns for all indicators over the land grid."""

    def __init__(self, *, allow_partial: bool = False) -> None:
        self.cells = load_grid(habitable_only=False)
        self.reg = load_indicators()
        self.cfg = load_climate()
        self.scenarios = self.cfg.periods["future"].scenarios
        self.allow_partial = allow_partial
        self.base: dict[str, NDArray[np.float64]] = {}
        self.fut: dict[str, NDArray[np.float64]] = {}
        self.models: dict[str, NDArray[np.float64]] = {}
        self.climate: dict[str, NDArray[np.float64]] = {}
        self._ctx: pd.DataFrame | None = None

    # --- NEX-GDDP ensemble ------------------------------------------------------------------
    def add_nex(self, include_future: bool = True) -> None:
        """All ``nex_ensemble`` indicators (and analogue variables)."""
        clims = all_climatologies(self.cfg, allow_partial=self.allow_partial)
        scen = self.scenarios if include_future else []
        models = available_models(clims, scen)
        if not models:
            raise RuntimeError("no model has complete NEX climatologies")
        log.info("NEX ensemble members used: %s", models)
        nex_inds = [i for i in self.reg.indicators if i.method == "nex_ensemble"]
        hist = {m: clims[(m, "historical")] for m in models}
        for ind in nex_inds:
            h = np.vstack([hist[m][ind.variable].to_numpy() for m in models])
            lo, hi = _bounds(ind)
            self.base[f"{ind.id}__base"] = np.clip(np.nanmedian(h, axis=0), lo, hi)
            for s in scen:
                f = np.vstack([clims[(m, s)][ind.variable].to_numpy() for m in models])
                r = ensemble_stats(
                    h, f, lower=lo, upper=hi, tolerance=AGREE_TOL.get(ind.units, 0.0)
                )
                _put(self.fut, ind.id, s, r)
                for k, m in enumerate(models):
                    self.models[f"{ind.id}__{s}__{m}"] = r.per_model_future[k]
        for var in ANALOG_VARS:
            h = np.vstack([hist[m][var].to_numpy() for m in models])
            self.climate[f"{var}__base"] = np.nanmedian(h, axis=0)
            for s in scen:
                f = np.vstack([clims[(m, s)][var].to_numpy() for m in models])
                r = ensemble_stats(h, f, lower=0.0 if var.startswith("pr") else None)
                self.climate[f"{var}__{s}"] = r.future_p50
        self.nex_models = models

    # --- Aqueduct ---------------------------------------------------------------------------
    def add_aqueduct(self, include_future: bool = True) -> None:
        """Water stress (single projection: no ensemble range)."""
        from haven.indicators.aqueduct import water_stress_h3

        ind = next(i for i in self.reg.indicators if i.method == "aqueduct")
        df = water_stress_h3()
        self.base[f"{ind.id}__base"] = df["baseline"].to_numpy()
        if include_future:
            for s in self.scenarios:
                v = df[s].to_numpy()
                self.fut[f"{ind.id}__{s}__p50"] = v
                self.fut[f"{ind.id}__{s}__lo"] = v
                self.fut[f"{ind.id}__{s}__hi"] = v
                self.fut[f"{ind.id}__{s}__delta"] = v - df["baseline"].to_numpy()
                self.fut[f"{ind.id}__{s}__agree"] = np.full(len(v), np.nan)

    # --- Coastal ----------------------------------------------------------------------------
    def add_coastal(self, include_future: bool = True) -> None:
        """Coastal flood exposure with the AR6 likely range of sea-level rise."""
        from haven.indicators.coastal import coastal_exposure_h3

        ind = next(i for i in self.reg.indicators if i.method == "coastal")
        df = coastal_exposure_h3()
        base = df["baseline"].to_numpy()
        self.base[f"{ind.id}__base"] = base
        self.base["ocean_frac"] = df["ocean_frac"].to_numpy()
        if include_future:
            for s in self.scenarios:
                self.fut[f"{ind.id}__{s}__p50"] = df[f"{s}_p50"].to_numpy()
                self.fut[f"{ind.id}__{s}__lo"] = df[f"{s}_p17"].to_numpy()
                self.fut[f"{ind.id}__{s}__hi"] = df[f"{s}_p83"].to_numpy()
                self.fut[f"{ind.id}__{s}__delta"] = df[f"{s}_p50"].to_numpy() - base
                # Sea level rises in every AR6 projection: exposure cannot decrease.
                self.fut[f"{ind.id}__{s}__agree"] = np.ones(len(base))

    # --- GAEZ × ISIMIP3b crops -----------------------------------------------------------------
    def add_gaez(self, include_future: bool = True) -> None:
        """Crop suitability: GAEZ baseline scaled by ISIMIP3b member yield ratios (15 members)."""
        from haven.indicators.gaez import baseline_suitability_h3
        from haven.indicators.isimip import crop_yield_ratios

        ind = next(i for i in self.reg.indicators if i.method == "gaez")
        base = baseline_suitability_h3()
        self.base[f"{ind.id}__base"] = base
        if include_future:
            lo, hi = _bounds(ind)
            ratios = crop_yield_ratios()
            for s in self.scenarios:
                keys = sorted(k for k in ratios if k.startswith(f"{s}__"))
                fut = np.vstack([base * ratios[k] for k in keys])
                hist = np.tile(base, (len(keys), 1))
                r = ensemble_stats(hist, fut, lower=lo, upper=hi, tolerance=50.0)
                _put(self.fut, ind.id, s, r)

    # --- ISIMIP3b fire ----------------------------------------------------------------------
    def add_isimip_fire(self, include_future: bool = True) -> None:
        """Burned area: BuRNN baseline scaled by each member's own relative change (15 members).

        The fire models disagree on absolute burned area by up to an order of magnitude, so the
        baseline is the ensemble of BuRNN1.1, which is trained on satellite (GFED) burned area,
        and the 2050 change is multiplicative: A_m = B * F_m / H_m, ratio clipped to [0, 5].
        """
        from haven.indicators.isimip import BASELINE_FIRE_MODEL, burned_area

        ind = next(i for i in self.reg.indicators if i.method == "isimip_fire")
        data = burned_area()
        members = sorted(k.split("__", 1)[1] for k in data if k.startswith("historical__"))
        ref = [m for m in members if m.startswith(f"{BASELINE_FIRE_MODEL}__")]
        lo, hi = _bounds(ind)
        base = np.clip(np.nanmedian([data[f"historical__{m}"] for m in ref], axis=0), lo, hi)
        self.base[f"{ind.id}__base"] = base
        if include_future:
            for s in self.scenarios:
                fut = []
                for m in members:
                    h, f = data[f"historical__{m}"], data[f"{s}__{m}"]
                    with np.errstate(divide="ignore", invalid="ignore"):
                        ratio = np.where(h > MIN_BURNED, f / h, 1.0)
                    fut.append(base * np.clip(np.nan_to_num(ratio, nan=1.0), 0.0, 5.0))
                hist = np.tile(base, (len(members), 1))
                r = ensemble_stats(hist, np.vstack(fut), lower=lo, upper=hi, tolerance=0.1)
                _put(self.fut, ind.id, s, r)

    # --- SSP population ---------------------------------------------------------------------
    def add_population(self, include_future: bool = True) -> None:
        """Population density today and in 2050 per SSP (single projection, no ensemble)."""
        from haven.indicators.ssp_population import population_2050

        ctx = self.context()
        land = (ctx["area_km2"] * ctx["land_frac"]).to_numpy()
        pop = ctx["population"].fillna(0.0).to_numpy()
        with np.errstate(divide="ignore", invalid="ignore"):
            dens = np.where(land > 0, pop / land, np.nan)
        ind = next(i for i in self.reg.indicators if i.method == "ssp_population")
        self.base[f"{ind.id}__base"] = dens
        if not include_future:
            return
        p50 = population_2050(pop, ctx["iso3"].fillna("").to_numpy(), self.scenarios)
        for s in self.scenarios:
            self.base[f"population_2050_{s}"] = p50[s]
            with np.errstate(divide="ignore", invalid="ignore"):
                v = np.where(land > 0, p50[s] / land, np.nan)
            self.fut[f"{ind.id}__{s}__p50"] = v
            self.fut[f"{ind.id}__{s}__lo"] = v
            self.fut[f"{ind.id}__{s}__hi"] = v
            self.fut[f"{ind.id}__{s}__delta"] = v - dens
            self.fut[f"{ind.id}__{s}__agree"] = np.full(len(v), np.nan)

    # --- Context ----------------------------------------------------------------------------
    def context(self) -> pd.DataFrame:
        """Location, population and administrative attribution (computed once)."""
        if self._ctx is not None:
            return self._ctx
        from haven.indicators.admin import admin_attributes, nearest_places
        from haven.indicators.population import population_h3

        c = self.cells[["h3", "lat", "lon", "area_km2", "land_frac", "elev_mean_m", "habitable"]]
        df = c.merge(population_h3(), on="h3", how="left")
        df = df.merge(admin_attributes(c), on="h3", how="left")
        df = df.merge(nearest_places(c), on="h3", how="left")
        self._ctx = df
        return df

    # --- Output -----------------------------------------------------------------------------
    def write(self, *, include_future: bool = True) -> None:
        """Write the tables, restricted to habitable cells."""
        ctx = self.context()
        keep = ctx["habitable"].to_numpy()
        base = pd.concat([ctx, pd.DataFrame(self.base)], axis=1).loc[keep].reset_index(drop=True)
        PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
        base.to_parquet(BASELINE_PATH, index=False)
        log.info("wrote %s (%d cells, %d columns)", BASELINE_PATH.name, len(base), base.shape[1])
        if include_future:
            h3 = self.cells["h3"].to_numpy()
            for path, cols in (
                (FUTURE_PATH, self.fut),
                (MODELS_PATH, self.models),
                (CLIMATE_PATH, self.climate),
            ):
                df = pd.concat([pd.DataFrame({"h3": h3}), pd.DataFrame(cols)], axis=1)
                df = df.loc[keep].reset_index(drop=True)
                df.to_parquet(path, index=False)
                log.info("wrote %s (%d cells, %d columns)", path.name, len(df), df.shape[1])


def build_tables(*, include_future: bool = True, allow_partial: bool = False) -> None:
    """Build every indicator from the registry and write the processed tables."""
    tb = TableBuilder(allow_partial=allow_partial)
    methods = {i.method for i in tb.reg.indicators}
    if "nex_ensemble" in methods:
        tb.add_nex(include_future)
    if "aqueduct" in methods:
        tb.add_aqueduct(include_future)
    if "coastal" in methods:
        tb.add_coastal(include_future)
    if "gaez" in methods:
        tb.add_gaez(include_future)
    if "isimip_fire" in methods:
        tb.add_isimip_fire(include_future)
    if "ssp_population" in methods:
        tb.add_population(include_future)
    tb.write(include_future=include_future)
