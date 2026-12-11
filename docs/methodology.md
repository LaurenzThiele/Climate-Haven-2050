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
    AQ[WRI Aqueduct<br/>water stress projections]
    DEM[Copernicus GLO-90 DEM<br/>+ AR6 sea-level rise]
    GAEZ[FAO GAEZ v4<br/>crop suitability]
    POP[HRSL + WorldCover<br/>population]
    NE[Natural Earth<br/>land, ice, admin]
    ERA[ERA5 / WeatherBench2<br/>validation only]
  end
  NEX -->|annual indices, 10 yrs/period| CLIM[per-model climatologies]
  CLIM -->|delta method| ENS[ensemble median + p10–p90<br/>+ model agreement]
  NE --> GRID[H3 r4 grid<br/>habitability mask]
  ENS --> TAB[indicator tables<br/>baseline · SSP2-4.5 · SSP5-8.5]
  AQ --> TAB
  DEM --> TAB
  GAEZ --> TAB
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
  **SSP2-4.5** and **SSP5-8.5**. Every second year is processed (10 years per period). That halves
  the 60 GB download, and a 10-year mean of annual indices is barely noisier than a 20-year one.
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

Thirteen indicators in eight themes, all configured in
[`config/indicators.yaml`](../config/indicators.yaml) (adding a NEX-based indicator needs no code
change). 12 are scored; annual precipitation is shown for context only.

| Theme | Indicator | Source and method |
|---|---|---|
| Heat | Hot days (Tmax > 35 °C) | NEX ensemble, annual count |
| Heat | Dangerous humid-heat days (wet-bulb ≥ 28 °C) | NEX: Stull (2011) wet-bulb from Tmax and RH *at the time of Tmax* (vapour pressure held at its daily mean). Using daily-mean RH with Tmax overstates peak wet-bulb by 2–4 °C in the humid tropics |
| Heat | Tropical nights (Tmin > 20 °C) | NEX ensemble |
| Comfort | Annual mean temperature | NEX; scored as distance from **13 °C**, the centre of the human climate niche (Xu et al. 2020) |
| Comfort | Seasonal temperature range | NEX; warmest minus coldest monthly mean |
| Cold | Frost days (Tmin < 0 °C) | NEX ensemble |
| Water | Baseline water stress | WRI Aqueduct 2015 projections (2040), basin level |
| Water | Longest dry spell (CDD) | NEX; annual maximum run of days < 1 mm |
| Water | Annual precipitation (context) | NEX |
| Extremes | Heaviest 5-day rainfall (Rx5day) | NEX |
| Coast | Coastal flood exposure | Bathtub model: share of a cell's land below 2 m extreme water + AR6 global-mean sea-level rise, on Copernicus GLO-90 |
| Fire | Hot-dry days (Tmax ≥ 30 °C and RH ≤ 30 %) | NEX; a fire-weather proxy |
| Food | Staple-crop suitability | FAO GAEZ v4: best of wheat, maize, wetland rice, soybean and sorghum (rain-fed, high input); 5 CMIP5 GCMs for 2050 |

Non-NEX indicators have their own uncertainty: GAEZ gives 5 GCMs (p10–p90 and agreement as for
NEX). Coastal exposure uses the AR6 *likely* range (17–83 %) of sea-level rise. Aqueduct
publishes a single projection per scenario.

**Plausibility checks** run automatically after every build (`haven qa`). Examples: Riyadh and
Jacobabad have more than 100 hot days a year, London fewer than 2; Singapore has more than 300
tropical nights; Moscow has more than 100 frost days; Amsterdam has more than 30 % of its land
exposed to coastal flooding while Denver has none. No indicator may have more than 5 % missing
cells, and values must stay within physical bounds. A failed check stops the pipeline. Every
indicator also gets a QA map (`docs/figures/qa/`).

## 4. Scoring

1. **Goodness:** each indicator is turned so that higher is better. "Lower is better" indicators
   are negated, and mean temperature becomes −|T − 13 °C|.
2. **Pooled percentile scale:** goodness values for the baseline *and both futures* are pooled,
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
   percentile of log GDP per capita (Natural Earth, a proxy for ND-GAIN, which is not reachable).
8. **Rankings:** cells with at least 50,000 people (one row per named place), first-level regions
   and countries with at least 1 million people. Group scores are population-weighted means.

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
  its value for the largest themes and more for small ones). For each cell, the share of draws
  that keep it in the top 10 %.
* **Validation:** the model baseline is compared with **ERA5** daily data (Google WeatherBench2,
  1.5°) for the same sampled years: hot days, frost days, mean temperature and annual
  precipitation (bias, RMSE and Pearson r, global and by latitude band). The reference is coarse,
  so this checks large-scale patterns only.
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

## 7. Web export

The processed tables are written as little-endian typed arrays: 16-bit indicator values and
scores, and 8-bit ranges, agreement and uncertainty fields, with the top code reserved for
missing values. They are gzip-compressed (about 13 MB in total) and decompressed in the browser.
`web/public/data/manifest.json` describes every field, range and source.

## 8. Limitations

* **Coarse models.** Even downscaled to 0.25°, the climate data do not resolve mountains,
  coasts or cities (no urban heat island). BCSD bias adjustment corrects the distribution of
  each variable separately, not compound events.
* **Tropical cyclones and storm surge** are not modelled explicitly. Coastal exposure is a
  bathtub model with *global-mean* sea-level rise, a uniform 2 m extreme-water allowance, and no
  subsidence or defences.
* **Water stress** comes from Aqueduct's 2015 projections (CMIP5). Their scenario pairs
  (SSP2-RCP4.5 and SSP2-RCP8.5) are mapped to SSP2-4.5 and SSP5-8.5, and the 2040 horizon stands
  in for 2050.
* **Food** comes from GAEZ v4's CMIP5 runs (RCP4.5/8.5), with deltas against a CRU-driven
  baseline.
* **Border effects:** hexagons mix conditions across coasts, borders and elevation gradients.
* **Climate only.** Governance, economy, health care, conflict, culture and migration policy
  are not included. They often matter more for where people can actually live.
* **Weights are subjective.** The presets and the Dirichlet analysis show how much the results
  depend on them.
* **Licences:** NEX-GDDP-CMIP6 is CC BY-SA 4.0 and GAEZ is CC BY-NC-SA 3.0 IGO, so the derived
  scores inherit share-alike and non-commercial terms.

## Optional upgrades (gated or unreachable sources)

| Upgrade | Why it was not used |
|---|---|
| ISIMIP impact models (water, crops, fire) | `data.isimip.org` not reachable from the build environment |
| Regional AR6 sea-level projections, GTSM extreme sea levels | `podaac-tools.jpl.nasa.gov`, `zenodo.org` blocked; Copernicus CDS needs an account |
| Aqueduct 4.0 (CMIP6-based) | `files.wri.org` blocked; the 4.0 bucket objects are not public |
| ND-GAIN adaptive capacity | `gain.nd.edu` blocked; GDP per capita used as a proxy |
| SSP gridded population (pressure theme) | `sedac.ciesin.columbia.edu` blocked |
| geoBoundaries, GeoNames | blocked; Natural Earth used instead |
| WorldClim / CHELSA validation | `geodata.ucdavis.edu` blocked; ERA5 via WeatherBench2 used instead |
| Seismic and volcanic hazards | GEM and Smithsonian GVP not reachable |

## References

* Fitzpatrick, M. C. & Dunn, R. R. (2019). Contemporary climatic analogs for 540 North American
  urban areas in the late 21st century. *Nature Communications* 10, 614.
* Hausfather, Z. et al. (2022). Climate simulations: recognize the 'hot model' problem.
  *Nature* 605, 26–29.
* Hersbach, H. et al. (2020). The ERA5 global reanalysis. *QJRMS* 146, 1999–2049.
* IPCC (2021). AR6 WG1, Chapter 9 (sea-level projections, Table 9.9).
* Stull, R. (2011). Wet-bulb temperature from relative humidity and air temperature. *Journal
  of Applied Meteorology and Climatology* 50, 2267–2269.
* Thrasher, B. et al. (2022). NASA Global Daily Downscaled Projections, CMIP6. *Scientific Data*
  9, 262.
* Williams, J. W., Jackson, S. T. & Kutzbach, J. E. (2007). Projected distributions of novel
  and disappearing climates by 2100 AD. *PNAS* 104, 5738–5742.
* Xu, C. et al. (2020). Future of the human climate niche. *PNAS* 117, 11350–11355.
