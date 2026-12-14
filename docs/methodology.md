# Methodology

Climate Haven 2050 asks: **where on Earth will the climate be most stable and liveable around
2050, and how sure can we be?** This document describes every step from raw data to the scores
in the web app. Design choices and their alternatives are logged in [DECISIONS.md](DECISIONS.md);
the dataset inventory with licences is in [data-sources.md](data-sources.md); results are in
[findings.md](findings.md). The uncertainty and validation analysis is executed in
[`notebooks/uncertainty_validation.ipynb`](../notebooks/uncertainty_validation.ipynb).

```mermaid
flowchart LR
  subgraph Sources
    NEX[NEX-GDDP-CMIP6<br/>8 models · daily · 0.25°]
    AQ[WRI Aqueduct 4.0<br/>water stress 2050]
    DEM[Copernicus GLO-90 DEM<br/>+ GTSM extremes + AR6 regional SLR]
    GAEZ[FAO GAEZ v4 baseline<br/>× ISIMIP3b crop yields]
    FIRE[ISIMIP3b fire models<br/>burned area]
    POP[HRSL + ISIMIP3b 2020<br/>× ISIMIP3b SSP population]
    NE[Natural Earth<br/>land, ice, admin]
    ERA[ERA5 1.5° · WeatherBench 2<br/>validation only]
  end
  NEX -->|annual indices, 10 yrs/period| CLIM[per-model climatologies]
  CLIM -->|delta method| ENS[ensemble median + p10–p90<br/>+ model agreement]
  NE --> GRID[H3 r4 grid<br/>habitability mask]
  ENS --> TAB[indicator tables<br/>baseline · SSP2-4.5 · SSP3-7.0 · SSP5-8.5]
  AQ --> TAB
  DEM --> TAB
  GAEZ --> TAB
  FIRE --> TAB
  GRID --> TAB
  POP --> TAB
  TAB --> SCORE[goodness → pooled percentile<br/>→ weighted Haven score]
  SCORE --> COMB[Change · Combined · rankings]
  SCORE --> UNC[model rank stability<br/>Dirichlet weight sensitivity]
  ERA --> VAL[ERA5 bias check]
  TAB --> ANA[climate analogues<br/>+ novelty]
  COMB --> WEB[web export<br/>gzip typed arrays]
  UNC --> WEB
  ANA --> WEB
  WEB --> APP[static web app<br/>MapLibre + deck.gl]
```

## 1. Spatial frame

* **Grid:** Uber H3 resolution 4 (mean cell area ≈ 1,770 km², edge ≈ 22 km). It has 89,768 cells
  with any land. Hexagons have near-equal area, no polar singularity and uniform neighbours,
  which suits ranking and analogue search. Cells crossing the antimeridian are split, and the
  pole caps are handled explicitly (`pipeline/src/haven/grid/h3grid.py`).
* **Aggregation:** every raster is aggregated with **exact-coverage area weights** (exactextract
  coverage fractions × spherical pixel area), with NaN-aware renormalisation. A cell's value is
  the area-weighted mean over its valid land pixels. Small-island cells that a coarse raster
  misses take the nearest valid cell's value within 100 km.
* **Habitability mask:** a cell is scored if it has at least 10 % land, at most 50 % ice
  (Natural Earth glaciated areas), a mean land elevation of 4,000 m or less (Copernicus GLO-90)
  and lies north of 60° S. **76,186 cells** pass. Masked cells appear grey on the map.

## 2. Climate data and the ensemble

* **Source:** NASA **NEX-GDDP-CMIP6 v2.0** (Thrasher et al. 2022), daily, 0.25°, bias-adjusted
  and downscaled with BCSD against the GMFD observational dataset. Variables: `tasmax`,
  `tasmin`, `pr`, `hurs`.
* **Ensemble (8 models, r1i1p1f1):** INM-CM5-0, NorESM2-MM, MIROC6, GFDL-ESM4, MPI-ESM1-2-HR,
  MRI-ESM2-0, EC-Earth3, ACCESS-CM2. Together they span ECS 1.9–4.7 °C. **Hot models** (ECS > 5 °C,
  e.g. CanESM5, UKESM1-0-LL), whose sensitivity is outside the IPCC AR6 *very likely* range,
  are excluded instead of down-weighted (Hausfather et al. 2022).
* **Periods:** baseline **1995–2014** (historical runs) and future **2041–2060** under
  **SSP2-4.5** (central), **SSP3-7.0** (high emissions, regional rivalry; the "business as usual"
  of Aqueduct 4.0 and ISIMIP3b) and **SSP5-8.5** (very high emissions). Every second year is
  processed (10 years per period). That halves the download, and a 10-year mean of annual
  indices is barely noisier than a 20-year one.
* **Bridging SSP2-4.5:** Aqueduct 4.0 and ISIMIP3b publish SSP1-2.6, SSP3-7.0 and SSP5-8.5 but
  not SSP2-4.5. For these sources SSP2-4.5 is interpolated between SSP1-2.6 and SSP3-7.0 by the
  global warming each scenario reaches in 2041–2060 (IPCC AR6 SPM Table SPM.1: 1.7, 2.0 and
  2.1 °C), i.e. SSP1-2.6 + 0.75 × (SSP3-7.0 − SSP1-2.6), member by member
  (`pipeline/src/haven/scenarios.py`).
* **Processing:** files are streamed from the public S3 bucket, verified against the published
  MD5 index, reduced to annual indices in memory and then deleted. No raw daily data is kept
  (`pipeline/src/haven/indicators/nex_job.py`).
* **Delta method:** each model's future change is computed against **its own** historical run
  (bias-cancelling). The published 2050 value is

  `baseline (median of the 8 historical climatologies) + median of the 8 model deltas`,

  with the **10th–90th percentile of deltas** as the range. Physical bounds (e.g. 0–366 days)
  are applied to absolute values.
* **Model agreement:** the share of models whose delta has the sign of the median delta. Changes
  below a small tolerance (0.5 days, 0.05 °C, 1 mm) count as "no change", so the tropics, where
  no model has frost, show full agreement rather than noise.

## 3. Indicators

Fifteen indicators in nine themes, all configured in
[`config/indicators.yaml`](../config/indicators.yaml) (adding a NEX-based indicator needs no code
change). 14 are scored; annual precipitation is shown for context only. The population-pressure
theme has weight 0 in every preset.

| Theme | Indicator | Source and method |
|---|---|---|
| Heat | Hot days (Tmax > 35 °C) | NEX ensemble, annual count |
| Heat | Dangerous humid-heat days (wet-bulb ≥ 28 °C) | NEX: Stull (2011) wet-bulb from Tmax and RH *at the time of Tmax* (vapour pressure held at its daily mean). Using daily-mean RH with Tmax overstates peak wet-bulb by 2–4 °C in the humid tropics |
| Heat | Tropical nights (Tmin > 20 °C) | NEX ensemble |
| Comfort | Annual mean temperature | NEX; scored as distance from **13 °C**, the centre of the human climate niche (Xu et al. 2020) |
| Comfort | Seasonal temperature range | NEX; warmest minus coldest monthly mean |
| Cold | Frost days (Tmin < 0 °C) | NEX ensemble |
| Water | Baseline water stress | WRI Aqueduct 4.0: 1979–2019 baseline and 2050 projections (opt/bau/pes → SSP1-2.6/SSP3-7.0/SSP5-8.5; SSP2-4.5 bridged), HydroBASINS level-6 catchments |
| Water | Longest dry spell (CDD) | NEX; annual maximum run of days < 1 mm |
| Water | Annual precipitation (context) | NEX |
| Extremes | Heaviest 5-day rainfall (Rx5day) | NEX |
| Coast | Coastal flood exposure | Bathtub model on Copernicus GLO-90: share of a cell's land below the local 1-in-100-year water level (GTSM reanalysis 1985–2014) + IPCC AR6 regional relative sea-level rise to 2050 (incl. vertical land motion) |
| Fire | Hot-dry days (Tmax ≥ 30 °C and RH ≤ 30 %) | NEX; a fire-weather proxy |
| Fire | Burned area | ISIMIP3b: LPJmL5.7.10-fire, VISIT, BuRNN1.1 × 5 GCMs, human influence fixed at 2015 |
| Food | Staple-crop suitability | FAO GAEZ v4 baseline (best of wheat, maize, wetland rice, soybean and sorghum; rain-fed, high input) × ISIMIP3b rain-fed yield ratio (LPJmL, EPIC-IIASA, PEPIC × 5 GCMs) |
| Pressure | Population density | Present-day population × ISIMIP3b SSP2/3/5 growth to 2050, per km² of land (weight 0 by default) |

Non-NEX indicators have their own uncertainty. Crop suitability and burned area use 15 ISIMIP3b
members (impact model × GCM) with the same delta method, p10–p90 and agreement as for NEX.
Coastal exposure uses the AR6 *likely* range (17–83 %) of regional sea-level rise. Aqueduct 4.0
and the population projections publish a single projection per scenario.

**ISIMIP3b details.** Files are read with HTTP range requests, only the 1995–2014 (historical) and
2041–2060 slices. Crops: per member, the 2050 ratio is Σ future / Σ historical rain-fed yield over
maize, rice, soybean and spring/winter wheat where the historical yield is at least 0.5 t/ha
(sums aggregated to H3 before dividing; ratio clipped to 0–2), with transient CO2 and 2015
management. Burned area: annual burned share of the cell. The process models differ by up to
10× in absolute burned area, so the baseline is the 1995–2014 ensemble of BuRNN1.1, a model
trained on satellite burned area, and each of the 15 members contributes its own relative change
(2050 = baseline × F/H, clipped 0–5). Human ignitions and land use are fixed at 2015, so the
change is climate- and CO2-driven.

**Coastal details.** Each coastal-zone cell takes the 100-year total water level (tide + surge)
of its nearest GTSM station and the 2050 sea-level change of its nearest AR6 1° grid point, both
within 400 km. Regional sea-level change ranges from about −1 m where land is rising (glacial
rebound in the Gulf of Bothnia and Alaska) to +0.6 m. Cells with no station within 400 km
(0.1 % of habitable cells; Caspian shore, upper St. Lawrence) are left missing.

**Population today.** Meta/CIESIN HRSL (~2020) summed per cell; in countries where HRSL holds
less than half of the national population (China, Russia, Iran, …, ~2.1 bn people), the
ISIMIP3b 2020 gridded population (15′) instead (D41).

**Population in 2050.** ISIMIP3b's gridded SSP population (Gao's NCAR SSP grids rescaled to the
national SSP totals) supplies a growth factor P2050 / P2020 for each cell's 15′ neighbourhood
(the national factor where the grid holds fewer than 500 people). Today's population times this
factor gives the 2050 population used for rankings and for the pressure indicator.

**Plausibility checks** run automatically after every build (`haven qa`). Examples: Riyadh and
Jacobabad have more than 100 hot days a year, London fewer than 2; Singapore has more than 300
tropical nights; Moscow has more than 100 frost days; Amsterdam has more than 30 % of its land
exposed to coastal flooding while Denver has none. No indicator may have more than 5 % missing
cells, and values must stay within physical bounds. A failed check stops the pipeline. Every
indicator also gets a QA map (`docs/figures/qa/`).

## 4. Scoring

1. **Goodness:** each indicator is turned so that higher is better. "Lower is better" indicators
   are negated, and mean temperature becomes −|T − 13 °C|.
2. **Pooled percentile scale:** goodness values for the baseline *and all three futures* are pooled,
   and each value is replaced by its mid-rank percentile in that pool (0–1). A score therefore
   means the same thing today and in 2050, and 2050 scores can be compared with today's. The
   alternative, ranking each period separately, would hide any global deterioration.
3. **Theme weights:** a preset (Balanced, Escape the heat, Water security, Coastal safety) or
   the user's sliders give each theme a weight. Within a theme the weight is split equally
   among its indicators. Weights are renormalised over the indicators available in a cell.
4. **Haven score** = weighted mean of indicator percentiles, shown as 0–100.
5. **Change** = Haven 2050 − Haven today.
6. **Combined score** (used for rankings) = 0.7 × Haven 2050 + 0.3 × percentile rank of Change.
   It rewards places that are good in 2050 *and* not deteriorating fast.
7. **Adaptive capacity (optional, off by default):** Combined × (1 − s + s × AC), where AC is the
   percentile of the chosen country-level measure: log GDP per capita (default) or ND-GAIN
   readiness (`adaptive_capacity.source`; the ND-GAIN zip must be placed manually because
   gain.nd.edu refuses automated downloads).
8. **Rankings:** cells with at least 50,000 people **in 2050** under the selected scenario (one
   row per named place), first-level regions (geoBoundaries ADM1, see §7a) and countries with
   at least 1 million people.
   Group scores are means weighted by 2050 population.

The web app recomputes steps 3–7 in the browser whenever weights change. A parity test
(`web/tests/parity.test.ts`) checks the TypeScript implementation against Python reference
scores for every preset and scenario (99th-percentile difference < 0.002).

## 5. Uncertainty and validation

* **Model spread:** the indicator ranges and agreement shares above.
* **Confidence view:** for each cell, the Haven change is recomputed with each model's own 2050
  climate (baseline median + that model's delta, other sources unchanged). Confidence is the
  share of models whose change has the sign of the ensemble change.
* **Rank stability:** the share of models under which a cell's Combined score is in the global
  top 10 %. Summaries by region are in `data/processed/region_model_stability.csv`.
* **Weight sensitivity:** 1,000 weight vectors drawn from a Dirichlet distribution centred on
  the preset (concentration 20: the standard deviation of each theme weight is about 40 % of
  its value for the largest themes and more for small ones). Themes the preset switches off
  (population pressure) stay at 0. For each cell, the share of draws that keep it in the top 10 %.
* **Validation against ERA5 (1.5°, WeatherBench 2):** for the same sampled years, hot days,
  frost days, mean temperature and annual precipitation from ERA5 daily aggregates, sampled at
  each H3 cell centre. Bias, RMSE and Pearson r, globally and by latitude band
  (`data/processed/validation_era5.csv`). 1.5° smooths extremes and mountains, so this checks the
  large-scale pattern, not fine-scale skill. A 0.25° check from the Copernicus CDS was planned
  but the CDS queue never processed the ~500 requests it needs (D47).
* **Water evaluation:** the direction of Aqueduct 4.0's SSP3-7.0 water-stress change is compared
  with the ISIMIP3b multi-model change in total runoff (H08, WaterGAP2-2e, MIROC-INTEG-LAND × 5
  GCMs, 2015 water use): falling runoff should go with rising stress. Demand growth also raises
  stress, so agreement is not expected everywhere (`data/processed/validation_water_isimip.csv`).
* **Redundancy:** Spearman correlations between indicators. The temperature-family indicators
  correlate strongly (|ρ| up to 0.95) but sit in different themes (heat, comfort, cold), so no
  theme is double-counted inside the weighting.

## 6. Climate analogues

For each cell, five features summarise its climate: annual mean, warmest-month and
coldest-month temperature, log annual precipitation and precipitation seasonality (coefficient of
variation of monthly totals). They are standardised by their global standard deviation. The 2050
feature vector is matched to the **nearest present-day climate among populated cells**
(≥ 10,000 people), so the analogue is a place people can visit (cf. Fitzpatrick & Dunn 2019).

A cell's 2050 climate is flagged **novel** if no present-day climate *anywhere on habitable
land* lies within the 99th percentile of the distances between present-day climates and their
most similar climate at least 500 km away. That threshold ignores the trivially similar
neighbouring hexagon (Williams & Jackson 2007).

## 7a. Regions and migration

**Regions** are an aggregation layer, not a new grid (D40): the climate inputs resolve about
25 km and three quarters of admin-2 units are smaller than one cell. Each geoBoundaries ADM1 or
ADM2 unit takes the population-weighted mean of the cells it overlaps, each cell split by the
share of its people living in the unit. Shares are measured on a 5′ raster (people per pixel
from HRSL, summed from its ~1 km overview, or from the ISIMIP3b 2020 grid in the HRSL gap
countries; pixel centres rasterised by unit); units too small to own a pixel attach to the
cell containing their representative point. The web app ships ADM1 outlines for the map and the
cell lists of every ADM1 and ADM2 unit, and recomputes region values in the browser.

**Net migration 2000–2019** (Niva et al. 2023; D42) is observed context, not a score input. The
analysis in [migration.md](migration.md) compares it with the Haven scores across the 42,621 Niva
admin-2 units using population-weighted rank correlations, within-country comparisons and a
population-density control.

## 7. Web export

The processed tables are written as little-endian typed arrays: 16-bit indicator values and
scores, and 8-bit ranges, agreement and uncertainty fields, with the top code reserved for
missing values. They are gzip-compressed (under 20 MB in total) and decompressed in the browser.
`web/public/data/manifest.json` describes every field, range and source.

## 8. Limitations

* **Coarse models.** Even downscaled to 0.25°, the climate data do not resolve mountains,
  coasts or cities (no urban heat island). BCSD bias adjustment corrects the distribution of
  each variable separately, not compound events.
* **Tropical cyclones** are represented only through GTSM's 1985–2014 surge statistics, which
  under-sample rare cyclone surges. Coastal exposure is a bathtub model without flood defences,
  wave set-up or hydrological connectivity; GTSM levels are taken at the nearest station.
* **SSP2-4.5 for Aqueduct and ISIMIP is interpolated** by warming level between SSP1-2.6 and
  SSP3-7.0; SSP2's own demand, land-use and population assumptions are not represented there.
* **Water stress** (Aqueduct 4.0) compares an observation-driven baseline with a CMIP6-forced
  2050 projection from one hydrological model; its future includes demand growth that differs by
  scenario.
* **Food** combines GAEZ's land suitability with crop-model yield changes that include CO2
  fertilisation; with fixed CO2 the projected losses would be larger. Irrigation is ignored.
* **Fire** models are uncertain and their baseline is simulated, not observed; human ignitions
  and fire suppression are held at 2015 levels.
* **Present-day population** is HRSL where available. HRSL and the ISIMIP3b 2020 grid disagree
  by more than a factor of two in 43 of 1,661 first-level regions with over 300,000 people
  (~37 M people in total; e.g. rural Angola and Madagascar, Bulawayo, and western Ireland,
  where HRSL v1.1 places only about 40 % of Connacht's census population). Neither source is
  right everywhere, so the gaps are reported rather than patched.
* **Population projections** rescale today's distribution by coarse SSP growth factors; they do
  not model internal migration or urbanisation in detail.
* **Border effects:** hexagons mix conditions across coasts, borders and elevation gradients.
* **Climate only.** Governance, economy, health care, conflict, culture and migration policy
  are not included. They often matter more for where people can actually live.
* **Weights are subjective.** The presets and the Dirichlet analysis show how much the results
  depend on them.
* **Licences:** NEX-GDDP-CMIP6 is CC BY-SA 4.0 and GAEZ is CC BY-NC-SA 3.0 IGO, so the derived
  scores inherit share-alike and non-commercial terms. ISIMIP3b data are CC0; Aqueduct 4.0,
  GTSM (C3S), AR6 sea level and ERA5 are CC BY 4.0.

## Not used or optional

| Item | Status |
|---|---|
| ND-GAIN readiness as adaptive capacity | Supported (`adaptive_capacity.source: ndgain_readiness`), but gain.nd.edu refuses automated downloads, so the zip must be placed in `data/raw/ndgain/` by hand; GDP per capita is the default |
| ISIMIP3b runoff | Used to evaluate Aqueduct 4.0, not scored (it would double-count water) |
| geoBoundaries, GeoNames | Not reachable; Natural Earth used instead |
| WorldClim / CHELSA validation | Not reachable; ERA5 1.5° (WeatherBench 2) used; 0.25° from the CDS not delivered (D47) |
| Seismic and volcanic hazards | GEM and Smithsonian GVP not reachable |

## References

* Fitzpatrick, M. C. & Dunn, R. R. (2019). Contemporary climatic analogs for 540 North American
  urban areas in the late 21st century. *Nature Communications* 10, 614.
* Hausfather, Z. et al. (2022). Climate simulations: recognize the 'hot model' problem.
  *Nature* 605, 26–29.
* Hersbach, H. et al. (2020). The ERA5 global reanalysis. *QJRMS* 146, 1999–2049.
* Fox-Kemper, B. et al. (2021). Ocean, cryosphere and sea level change. In *Climate Change 2021:
  The Physical Science Basis* (IPCC AR6 WG1), Chapter 9.
* Garner, G. G. et al. (2021). IPCC AR6 Sea Level Projections, version 20210809. Zenodo,
  doi:10.5281/zenodo.6382554.
* Jägermeyr, J. et al. (2021). Climate impacts on global agriculture emerge earlier in new
  generation of climate and crop models. *Nature Food* 2, 873–885.
* Kuzma, S. et al. (2023). Aqueduct 4.0: Updated decision-relevant global water risk
  indicators. Technical Note, World Resources Institute.
* Muis, S. et al. (2020). A high-resolution global dataset of extreme sea levels, tides, and
  storm surges, including future projections. *Frontiers in Marine Science* 7, 263.
* Stull, R. (2011). Wet-bulb temperature from relative humidity and air temperature. *Journal
  of Applied Meteorology and Climatology* 50, 2267–2269.
* Thrasher, B. et al. (2022). NASA Global Daily Downscaled Projections, CMIP6. *Scientific Data*
  9, 262.
* Williams, J. W., Jackson, S. T. & Kutzbach, J. E. (2007). Projected distributions of novel
  and disappearing climates by 2100 AD. *PNAS* 104, 5738–5742.
* Xu, C. et al. (2020). Future of the human climate niche. *PNAS* 117, 11350–11355.
