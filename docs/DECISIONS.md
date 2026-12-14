# Decision log

Every non-obvious choice made while building Climate Haven 2050, with the alternatives considered.
Newest entries at the bottom. Dates are build dates.

| # | Date | Decision | Alternatives considered | Reason |
|---|------|----------|------------------|--------|
| D01 | 2026-12-11 | Develop on the session branch `ccr-59a94913-g3aupb` instead of `build/v1`. | `build/v1` | The cloud session is pinned to this branch for pushes; the PR into `main` is opened from it. |
| D02 | 2026-12-11 | **Single climate source: NASA NEX-GDDP-CMIP6 v2.0** (daily, 0.25°, BCSD bias-adjusted) for every climate indicator, including mean temperature and precipitation. | World Bank CCKP CMIP6 collection; WorldClim 2.1 CMIP6 | `climateknowledgeportal.worldbank.org`, `cckpapi.worldbank.org` and `geodata.ucdavis.edu` (WorldClim) are blocked by the session's network allowlist. NEX-GDDP-CMIP6 is open (CC BY-SA 4.0 / CC BY 4.0), MD5-indexed, and using one bias-adjusted product for all climate indicators keeps baseline and future internally consistent. |
| D03 | 2026-12-11 | Ensemble of **8 models** spanning ECS 1.9–4.7 °C (INM-CM5-0, NorESM2-MM, MIROC6, GFDL-ESM4, MPI-ESM1-2-HR, MRI-ESM2-0, EC-Earth3, ACCESS-CM2); **hot models (ECS > 5 °C) excluded**. | All 35 NEX models; TCR-screened subset | AR6 assesses ECS very likely 2–5 °C; Hausfather et al. (2022) recommend screening hot models for impact studies. 8 models balance spread estimation against the ~245 MB per variable-year download cost. |
| D04 | 2026-12-11 | **10 of 20 years per period** (every second year: 1995, 1997 … 2013; 2041, 2043 … 2059). | All 20 years | Halves the 470 GB raw volume to ~235 GB, which is streamed and discarded. Climatological means of 10 years × 8 models are robust; extreme-count noise is reduced by the multi-model ensemble. |
| D05 | 2026-12-11 | **Baseline = multi-model median of the bias-adjusted historical runs (1995–2014)**, not a separate observational product. 2050 absolute values = baseline + ensemble-median delta, where each model's delta is its own future minus its own historical. | GMFD/ERA5 daily observations as baseline | NEX-GDDP is quantile-mapped to GMFD observations, so its historical runs reproduce the observational climatology by construction; a separate daily observational dataset is not reachable (ERA5 daily via CDS needs an account). ERA5 climatologies on Google Cloud are used for independent validation in Phase 5. |
| D06 | 2026-12-11 | Humid heat: daily peak wet-bulb from **Tmax and RH adjusted to the time of Tmax** (constant daily vapour pressure), Stull (2011) formula; indicator = days with Tw ≥ 28 °C. | Tw from Tmax + daily-mean RH; NOAA heat index | Tmax + daily-mean RH overstated peak Tw by 2–4 °C (e.g. Singapore 138 days ≥ 30 °C). With the vapour-pressure adjustment, peaks match observed magnitudes (Kolkata ~30 °C, Riyadh ~22 °C). 28 °C is a commonly used danger threshold for sustained activity. |
| D07 | 2026-12-11 | Use the provider's MD5 index (`index_v2.0_md5.txt`) to verify each NEX file; other downloads get a SHA-256 recorded in `config/checksums.lock.json` on first fetch (trust on first use). | No verification | Required for reproducibility; detects silent upstream changes. |
| D08 | 2026-12-11 | Created `main` as a single empty root commit so the final pull request has a base branch. | Push scaffold to `main` directly | The repository was empty; an empty base keeps the whole build reviewable in one PR. |
| D09 | 2026-12-11 | Water stress from **WRI Aqueduct Water Stress Projections (2015)**: baseline and 2040 values under SSP2-RCP4.5 (→ our SSP2-4.5) and SSP2-RCP8.5 (→ our SSP5-8.5). Baseline = `ws40SStr / ws40SScr`. | Aqueduct 4.0 (2023) | Aqueduct 4.0 files at `files.wri.org` are blocked, and its objects on WRI's `wri-projects` bucket return 403 (listable but not public). The 2015 projections are published by WRI on its public Resource Watch bucket (CC BY 4.0) and contain baseline and future in one internally consistent dataset. Caveats: CMIP5 climate, horizon **2040** (not 2050), SSP5-8.5 mapped to SSP2-RCP8.5 (same radiative forcing, SSP2 demand). Aqueduct 4.0 listed as an optional upgrade. |
| D10 | 2026-12-11 | Water-stress basins with change factor 0 (undefined; 1,908 basins, mostly near-zero use or arid) get baseline = 2040 value; "Arid and low water use" basins score 5 (Aqueduct convention). | Treat as missing | Treating them as missing left 14 % of habitable cells without a baseline; "no change" is the conservative reading of an undefined change ratio. |
| D11 | 2026-12-11 | **Population: HRSL (Meta/CIESIN, CC BY 4.0) + dasymetric fallback.** Countries where HRSL captures < 50 % of the Natural Earth `POP_EST` (China, Russia, Canada, Australia, Iran, Myanmar, Sudan, Ukraine, …) get their national total allocated by ESA WorldCover 2021 built-up area. Total 7.73 bn (2.06 bn via fallback). | GHSL, WorldPop, GPW | GHSL (`jeodpp.jrc.ec.europa.eu`), WorldPop and SEDAC/GPW are blocked; HRSL and WorldCover are on AWS Open Data. Dasymetric allocation by built-up area understates density contrasts within fallback countries (documented). |
| D12 | 2026-12-11 | HRSL and WorldCover are read at their 32× COG overviews (~1 km / ~320 m). | Full resolution (~TB) | Verified that HRSL overview sums equal full-resolution sums (within 1.6 %) and that WorldCover built-up share is stable across overview levels (6.9 % vs 6.5 %). |
| D13 | 2026-12-11 | **Adaptive capacity: log GDP per capita** (Natural Earth admin-0 `GDP_MD`/`POP_EST`, World Bank 2019 vintage) as a proxy for ND-GAIN readiness; only used in the optional, off-by-default modifier. | ND-GAIN readiness; World Bank WDI API | `gain.nd.edu` and `api.worldbank.org` are blocked. ND-GAIN is listed as an optional upgrade. |
| D14 | 2026-12-11 | **Coastal exposure: bathtub model on Copernicus GLO-90** with a 2 m extreme-water allowance + IPCC AR6 GMSL rise for 2050 (SSP2-4.5: 0.20 m [0.17–0.26]; SSP5-8.5: 0.23 m [0.20–0.29], AR6 WG1 Table 9.9). Ocean = Natural Earth non-land minus the Caspian; coastal zone = ocean-touching cells + 2 H3 rings; pixels < −10 m ignored. | AR6 regional projections (NASA tool, Zenodo), GTSM extreme sea levels (CDS), CoastalDEM | `podaac-tools.jpl.nasa.gov`, `zenodo.org` and Copernicus CDS are blocked/gated. Global-mean SLR omits regional patterns and vertical land motion (subsiding deltas are underestimated); the uniform 2 m allowance replaces spatially varying extreme sea levels. All documented as limitations; regional AR6 + GTSM listed as optional upgrades. |
| D15 | 2026-12-11 | **Food: GAEZ v4 best-staple suitability** (wheat, maize, wetland rice, soybean, sorghum; rain-fed, high input) from FAO's official AWS bucket; future = 5 CMIP5 GCMs × RCP4.5/8.5 (2050s). Deltas vs the CRU-driven 1981–2010 baseline (GAEZ publishes no per-GCM historical runs). | ISIMIP/GGCMI yields | `data.isimip.org` blocked. CMIP5 RCPs map to SSP2-4.5/SSP5-8.5 by forcing. |
| D16 | 2026-12-11 | Admin-1 regions and countries from **Natural Earth 1:10m** (public domain) instead of geoBoundaries; city labels from Natural Earth populated places instead of GeoNames. | geoBoundaries CGAZ, GeoNames | `www.geoboundaries.org` and `download.geonames.org` are blocked; Natural Earth is on GitHub and public domain. |
| D17 | 2026-12-11 | **Dropped:** gridded SSP population projections ("pressure" theme) and the optional seismic/volcanic hazard theme. | SEDAC/NCAR SSP population, ISIMIP, GEM, Smithsonian GVP | No reachable open source (`sedac.ciesin.columbia.edu`, `data.isimip.org`, `zenodo.org`, `volcano.si.edu` blocked). Documented under limitations and optional upgrades. |
| D18 | 2026-12-11 | Habitability mask: land ≥ 10 %, ice ≤ 50 % (Natural Earth glaciated areas), mean land elevation ≤ 4,000 m (Copernicus DEM), latitude ≥ 60° S. Result: 76,186 of 89,768 land cells. | Different thresholds | 10 % land keeps coastal and island cities; 4,000 m excludes the high Tibetan and Andean plateaus while keeping La Paz-type cities in cells with lower mean elevation. |
| D19 | 2026-12-11 | GAEZ code **−1 on land is read as suitability 0**, −9 (ocean) as missing. −1 covers deserts and boreal/polar land that GAEZ excludes from crop modelling (no growing period); treating it as missing left 23 % of habitable cells without a food score and would have let the renormalised Haven score ignore food exactly where it is worst. | Keep −1 as missing | The −1 pixels coincide with hyper-arid and permafrost zones (checked: Sahara, Siberia, northern Canada, central Australia). |
| D20 | 2026-12-11 | **Validation reference: ERA5 daily from Google WeatherBench2** (`gs://weatherbench2`, public, 1.5° conservative regrid), sampled at H3 cell centres (nearest). Bias / RMSE / correlation of tx_gt35, tn_lt0, mean temperature and precipitation for the baseline years. | ERA5 from the Copernicus CDS; CHELSA/WorldClim | CDS needs an account; WorldClim (`geodata.ucdavis.edu`) and CHELSA are not reachable. 1.5° smooths extremes, so validation is a sanity check of the large-scale pattern, not a fine-scale skill score. |
| D21 | 2026-12-11 | `zarr>=3` (instead of `<3`). | Pin xarray older | Current xarray passes `zarr_format`, which zarr 2 rejects; zarr 3 reads the WeatherBench2 v2 stores. |
| D22 | 2026-12-11 | Coastal histograms read **all 10,743 coastal-zone DEM tiles**, not only tiles that touch low ground. | Skip tiles with min elevation > threshold | A skip needs the tile minimum, which is as expensive as reading it; correctness over a ~10 min saving. |
| D23 | 2026-12-11 | **Web data is committed** (`web/public/data`, a few MB) and the Pages workflow only builds the front end. | Run the pipeline in CI | The full pipeline downloads ~60 GB and runs for hours; committing the small derived assets keeps deploys fast and reproducible, and `make all` regenerates them. |
| D24 | 2026-12-11 | **Novel-climate reference is separation-aware:** the 99th percentile of each present-day candidate's distance to its most similar candidate ≥ 500 km away. | Plain nearest-neighbour distance (the next hexagon) | Neighbouring hexagons are near-identical, so the plain reference (0.23 SD) flagged 23 % of cells as novel. Novelty is also judged against **all habitable cells** (a climate is novel only if it exists nowhere on land today), while the analogue itself is still a populated place; matching only against populated cells had flagged cold, empty regions whose future climate exists today but without 10,000 people. Result (3-model dry run): 0.2 % (SSP2-4.5) and 0.9 % (SSP5-8.5) of cells novel by 2050, consistent with novel climates emerging mainly after mid-century (Williams et al. 2007). Unit-tested on synthetic climates. |
| D25 | 2026-12-11 | **Web assets are gzip files** decompressed in the browser (`DecompressionStream`, gzip magic sniffed); indicator scores and reference scores are 16-bit. | Plain binaries; 8-bit scores | Uncompressed export was 19.6 MB (limit 20 MB); gzip brings it to ~13 MB including the 16-bit scores, which tighten JS/Python parity from 1 % to 0.2 % (p99). |
| D26 | 2026-12-11 | **MapLibre GL 5.24** (not 6.x). | MapLibre 6.22 | deck.gl 9.4's interleaved `MapboxOverlay` reads `map.transform.height`, which MapLibre 6 no longer exposes (runtime error); 5.24 is the supported pairing. |
| D27 | 2026-12-11 | Place rankings list each **named place once** (its best cell). | One row per cell | Several adjacent cells share a nearest city, which repeated names such as Latacunga in the top 20. |
| D28 | 2026-12-12 | **Three scenarios: SSP2-4.5, SSP3-7.0, SSP5-8.5.** SSP3-7.0 added for all 8 NEX models (same years and method). | Keep two scenarios; replace SSP2-4.5 | SSP3-7.0 is the "business as usual" pathway of Aqueduct 4.0 and ISIMIP3b and a plausible high-emission, low-development world; SSP2-4.5 is kept as the central pathway. |
| D29 | 2026-12-12 | **SSP2-4.5 bridged by global warming level** for sources that do not publish it (Aqueduct 4.0, ISIMIP3b): value = SSP1-2.6 + 0.75 × (SSP3-7.0 − SSP1-2.6), from AR6 2041–2060 best estimates 1.7 / 2.0 / 2.1 °C. Applied per member for ISIMIP. | Map SSP2-4.5 to SSP3-7.0 or SSP1-2.6; drop the source | Warming level is the main driver of 2050 climate impacts; the interpolation ignores SSP2's different socio-economic assumptions (documented limitation). |
| D30 | 2026-12-12 | **Water stress from Aqueduct 4.0** (supersedes D09, D10): baseline `bws_score` (1979–2019), 2050 scores for opt / bau / pes mapped to SSP1-2.6 / SSP3-7.0 / SSP5-8.5. | Keep the 2015 projections | `files.wri.org` is now reachable. Aqueduct 4.0 uses CMIP6, reaches 2050 and covers SSP3-7.0 and SSP5-8.5 directly. The baseline comes from the observation-driven run and the future from the CMIP6-forced ensemble (r = 0.94 across catchments, median change 0); accepted and documented. |
| D31 | 2026-12-12 | **Coastal: local 100-year water level (GTSM reanalysis 1985–2014, C3S CDS) + AR6 regional relative SLR for 2050 (incl. vertical land motion, medium confidence, 17/50/83 %)** (supersedes D14's 2 m allowance and global-mean SLR). Each coastal cell takes the nearest GTSM station and nearest AR6 1° grid point (≤ 400 km). The 9 GB AR6 archive on Zenodo is read with HTTP range requests (three ~70 MB members). | Keep the uniform 2 m + GMSL | Both sources became reachable. 73 habitable cells (0.1 %; Caspian shore, upper St. Lawrence) have no GTSM station within 400 km and are left missing rather than filled. |
| D32 | 2026-12-12 | **Food 2050 = GAEZ baseline × ISIMIP3b rain-fed yield ratio** (supersedes D15's CMIP5 future). Members: LPJmL, EPIC-IIASA, PEPIC × 5 GCMs; crops maize, rice, soybean, spring and winter wheat; transient CO2 (`default`), 2015 management; ratio = Σ future / Σ historical yield over crops grown ≥ 0.5 t/ha, aggregated as sums before division, clipped to [0, 2]. | GAEZ CMIP5 futures; yields as a separate indicator | GAEZ's own futures are CMIP5 and lack SSP3-7.0; keeping the GAEZ baseline preserves its land-suitability information (soils, terrain) while the change comes from current crop models. CO2 fertilisation is included as in GGCMI's main results; it makes the projections less pessimistic than fixed-CO2 runs. |
| D33 | 2026-12-12 | **New fire indicator: ISIMIP3b burned area** (LPJmL5.7.10-fire, VISIT, BuRNN1.1 × 5 GCMs; `2015soc` in historical and future so the change is climate-driven), alongside the hot-dry-days proxy; the fire theme weight is split between them. **Baseline = BuRNN1.1 historical ensemble** (a model trained on satellite burned area); **2050 = baseline × each member's own ratio F/H** (clipped 0–5; ratio 1 where H < 0.1 %/yr). | Replace the proxy; median of all 15 members with additive deltas; GFED observations as baseline | Fire models add fuel and vegetation dynamics the weather proxy lacks. The first build used the 15-member median of absolute values and failed the QA check (northern-Australian savanna at 4.5 %/yr, observed ~20–40 %): VISIT simulates ~2 %/yr almost everywhere and LPJmL jumps from 4 to 57 %/yr between neighbouring cells, so a median of absolutes with additive deltas mixes incompatible levels. A multiplicative delta on an observation-trained baseline keeps every member's signal without its level bias. GFED itself is not on the allowlist. |
| D34 | 2026-12-12 | **ISIMIP data are read with HTTP range requests** (h5py on a seekable HTTP file; one chunk per time step), only the 1995–2014 and 2041–2060 slices; per-file period means cached in `data/interim/isimip`. | Download whole files (~13 GB for fire alone) | Same results at ~1/8 of the transfer; file URLs come from the ISIMIP API and are recorded in `data/raw/isimip/index.json`. |
| D35 | 2026-12-12 | **ERA5 validation at 0.25° from the CDS** (supersedes D20): hot and frost days from the ERA5 post-processed daily statistics (daily max/min of hourly 2 m temperature, UTC days), mean temperature and precipitation from ERA5 monthly means; same 10 sampled baseline years; ERA5 points averaged within each H3 cell (cos-latitude weights). Daily fields are requested one month at a time, reduced to exceedance counts and deleted. | WeatherBench2 1.5° | A CDS key is now available. 0.25° resolves topography and coastal gradients that 1.5° smoothed away, so the validation now measures NEX skill at the scale of our grid. |
| D36 | 2026-12-12 | **2050 population per SSP** from ISIMIP3b gridded population (15′; Gao's NCAR SSP grids rescaled to ISIMIP national totals; SSP2/3/5 ↔ SSP2-4.5/3-7.0/5-8.5). Used as a growth factor P2050/P2020 on today's population (national factor where the SSP grid has < 500 people in a cell's footprint). Rankings and region/country aggregation use 2050 population. | Wang et al. 1 km SSP population (figshare); NASA SEDAC | `api.figshare.com` is not allowed and SEDAC is not reachable; ISIMIP's grid is CC0, documented and on an allowed host. Growth factors keep our more detailed present-day distribution. |
| D37 | 2026-12-12 | **Population-pressure theme** (people per km² of land, today and 2050) with **weight 0 in every preset**; the Dirichlet weight sampler keeps zero-weight themes at 0. | Weight > 0 by default | Density is not a climate property and a positive default would reward empty land; users can raise it in the app. |
| D38 | 2026-12-12 | **ND-GAIN readiness supported but not the default** adaptive-capacity source (`adaptive_capacity.source`). | Make ND-GAIN the default | `gain.nd.edu` answers automated requests with a bot-trap 403 even though the host is allowed, so the zip cannot be fetched reproducibly. The loader reads `data/raw/ndgain/ndgain_countryindex_2026.zip` once placed manually and fails loudly if selected without it; GDP per capita remains the default proxy. |
| D39 | 2026-12-12 | **ISIMIP3b runoff as an evaluation of Aqueduct 4.0** (H08, WaterGAP2-2e, MIROC-INTEG-LAND × 5 GCMs, SSP3-7.0): sign consistency between Aqueduct's stress change and the multi-model runoff change, not an input to the score. | Add runoff as a scored indicator | Aqueduct already integrates supply and demand; scoring runoff too would double-count water. |
| D40 | 2026-12-12 | **Regions as an aggregation layer, not a new grid.** Scores stay on H3 r4; geoBoundaries CGAZ ADM1 (3,224 units) is a map layer and ADM2 (49,349) is searchable with a details panel. A region value is the population-weighted mean of the cells it overlaps, each cell split by the share of its people living in the region (overlaps measured on a 5′ population raster: HRSL summed to 5′, ISIMIP3b 2020 in the HRSL gap countries, matching the cell population sources — spreading the 15′ ISIMIP grid evenly gave small suburban units the people of the whole city around them; units too small to own a 5′ pixel attach to the cell containing their representative point). The browser recomputes region values from the cell scores, so custom weights work for regions too. Region rankings (Python and web) use this ADM1 aggregation; each cell's region label is the ADM1 unit holding most of its people. | Score admin-2 units directly; ship ADM2 outlines | The climate inputs resolve ~25 km and 74 % of admin-2 units are smaller than one cell, so admin-2 scores would mostly repeat a pixel with false precision. ADM2 outlines would add several MB against the 20 MB budget. geoBoundaries is used because GADM (the basis of most admin datasets, incl. Niva et al.) forbids redistribution; geoBoundaries boundaries are all openly licensed per country (mostly ODbL / CC BY / public domain, a few CC BY-SA). |
| D41 | 2026-12-12 | **Present-day population outside HRSL from the ISIMIP3b 2020 grid** (supersedes the ESA WorldCover built-up dasymetric fallback). Affects the ~2.1 bn people in countries where HRSL covers < 50 % of the national total (China, Russia, Iran, …). | Keep the built-up allocation | Building the ADM1 layer exposed that the built-up allocation put 162 M people in Shandong and 138 M in Hebei (census ~101 M and ~75 M) and 34 M in Sichuan (~84 M): built-up area is a poor proxy across a country as varied as China. The ISIMIP 2020 grid reproduces provincial totals closely and agrees with HRSL where both exist (India 1,388 vs 1,384 M; USA 329 vs 329 M). Scores and population-weighted results were rebuilt. |
| D42 | 2026-12-12 | **Observed net migration 2000–2019** from Niva et al. (2023, Zenodo 7997134, CC BY 4.0), admin-2 table (mean of the 20 annual rates). Used as context (web view, details) and for `docs/migration.md`; not part of any score. The analysis uses the 42,621 Niva units directly (scores aggregated to them as in D40); the web shows the rate per cell (people-weighted mean of the overlapping units). | Niva's 5′ gridded rasters | The grid's per-pixel rates are relative to the authors' own population grid, which is not published; with any other population weights the global mean was far from zero (±140 ‰ over 20 years). The admin-2 table passes that check (−0.4 ‰/yr) and is the aggregation level the authors recommend. Only attribute values are used; Niva's GADM-derived polygons are not redistributed. |
| D43 | 2026-12-12 | **Local house prices from official open sources, as growth 2015–2024 relative to the country** (`haven.housing`, `docs/housing.md`). Finest source per country: RWI-GEO-REDX 1 km grid (DEU), UK HPI local authorities (GBR), FHFA counties (USA), SCB kommuner (SWE), MLIT official land-price points (JPN); OECD regional indices (TL2/TL3) for 16 more countries via `config/housing_oecd_regions.yaml`. Source units reach the cells through the Niva/GADM admin-2 polygons (name match within a country) or their coordinates. Cells carry nominal growth, growth minus the national mean of the same source (pp/yr) and, where levels exist, the level relative to the national mean. Not part of any score. | Zillow ZHVI, Census ACS, Lepetit et al. 192-city levels, Eurostat national HPI | Zillow's terms page refuses automated reads, so its licence could not be checked; ACS needs an API key in the URL, which the credential proxy cannot inject; city snapshots give no growth; national indices say nothing about where in a country. Within-country relative growth removes national inflation, rates and policy and makes indices, mix-adjusted averages and land prices comparable inside a country. RWI forbids redistributing the dataset: only cell aggregates are exported. The OECD licence could not be verified from the build environment and is marked as such in `config/sources.yaml`. |

### D44 — Regions only in the interface; the answer page leads (2026-12-12)

The map shows first-level administrative regions only; the H3 grid stays the computation unit
(the climate inputs resolve ~25 km) and is explained in the methods, not drawn. The app opens on
the question "Will your place stay liveable in 2050?" and answers it for a place, region or
district: verdict and score, the largest indicator shifts with the model range, the climate
analogue, observed migration (unit, parent region, country, world) and local house prices where
open data cover at least half of its people. Housing statistics group cells by the *source's*
country, so border cells filled from a neighbour's data are compared with that neighbour (this
changed the country count from 26 grid countries to the 20 source countries; ρ moved by <0.01).
Map clicks are picked through MapLibre's click event, because the interleaved deck.gl overlay
did not forward clicks to the layer.

## D45 — Eight more national house-price sources (2026-12-12)

Added official open sources for China (NBS 70-city second-hand index, via a pinned MIT-licensed
GitHub compilation), Taiwan (MOI actual-price registration, county medians per m²), Norway (SSB
06035, detached houses, carried across the 2017–2024 municipal mergers with KLASS code changes),
Poland (GUS BDL powiat medians; GADM names powiats by seat, so adjectives are matched by prefix
plus a short table of irregular ones), the Netherlands (CBS 83625NED, municipalities with the
same code in both years), France (DVF commune medians aggregated to départements), Ireland (CSO
HPA02 county medians) and Colombia (DANE IPVN, new dwellings, from 2016). Coverage went from 20
countries and 1.1 bn people to 24 countries and 1.68 bn; within-country ρ of relative growth
with net migration is +0.37 and with Haven change (SSP2-4.5) −0.05, so the finding stands.
The OECD regional index still fills cells a national source misses (merged Dutch municipalities,
Alsace-Moselle). API responses are cached but not pinned in the checksum lock, since providers
regenerate them. Not used: Mexico SHF (gob.mx terms forbid redistribution), the Anjuke/58.com
panels (scraped, rights unclear), Finland's StatFin (CC BY 4.0, but only at the same region
level as the OECD series already used) and Luxembourg (46 communes, apartments only). Blocked
by bot protection: Stats SA, Statbel, NZ tenancy; INE Portugal returned 403. The NBS's own terms
of use could not be read from the build environment; only derived growth rates are published.

## D46 — House prices are a docs-only analysis (2026-12-12)

The housing result is a null finding: within countries, price growth follows migration, not
projected climate change. It is kept as a short write-up (docs/housing.md, README key findings)
and the pipeline stays runnable (`haven housing`). It is removed from the app: no Housing map
view, no place-page section, no landing finding, no per-cell price fields in the export. The
housing sources are also left out of the app's attribution list. That also keeps the
non-commercial RWI data and the sources whose terms could not be verified (OECD, NBS) out of
the published app. The landing page now leads with the stronger migration result: about 150 M
net migrants 2000–2019 settled where the climate declines most (SSP2-4.5).

## D47 — ERA5 validation stays at 1.5° (2026-12-14)

D35 planned a 0.25° ERA5 validation from the Copernicus CDS. It needs about 500 requests (two
daily counts × 20 years × 12 months, plus monthly means); none was processed by the CDS queue in
two days, and no CDS data were ever downloaded. The published validation numbers have always
come from the 1.5° WeatherBench 2 check (D20), so the code is restored to that path (it runs from
the cached climatology) and the docs say so. The CDS helper stays for the GTSM coastal data.
D35 is superseded.

## D48 — Migration and housing removed entirely (2026-12-14)

Both analyses gave weak or null results (migration ρ ≈ +0.01 within countries; house prices
ρ ≈ −0.05 against projected change), and the migration map view added a separate layer with its
own legend, scale and data for little insight. Everything that the app does not use is removed:
the `haven migration` and `haven housing` commands, their modules, tests, figures and docs pages,
the Niva et al. (2023) and the 14 house-price sources in `config/sources.yaml` and the lock file,
the Migration map view and answer-page section, and the migration fields in the web export. The
geoBoundaries regions pipeline stays because the map is built on it. D42–D46 are kept as history
and are superseded by this entry.

## D49 — Shared-topology boundaries, districts on the map, two map views (2026-12-14)

The region fills were simplified per polygon (geoBoundaries) while the borders and coastline on
top came from Natural Earth, so the two drifted apart, and neighbouring fills left slivers. The
export now writes `adm1.topo.json` and `adm2.topo.json` with mapshaper (pinned in
`web/package.json`), simplified on the shared topology; the browser draws fills, region borders
and country borders from the same arcs, and the Natural Earth basemap is gone. ADM2 districts
replace the ADM1 fills from zoom 4.5 (outlines load on first use). Both levels are simplified to
the same 4 km distance tolerance on a ~1.3 km grid, so the districts are never coarser than the
regions (a percentage of vertices left ADM2 visibly coarser); that is what fits the 20 MB budget.

The map has two views: *Haven 2050* and *Change*. The today/2050 toggle is gone because Change
already shows the difference, and the Confidence view is gone because model agreement is shown
on every place page. Both views use the diverging ramp: Change around zero, Haven around the
median region (the score has no natural zero), so red always means "less liveable".

## D50 — A cell is named after the largest city inside it (2026-12-14)

Cells were labelled with the Natural Earth place nearest their centre. A smaller neighbour could
then name the cell that contains a megacity, and the megacity disappeared from search and the
rankings: Tokyo showed as Kawagoe, New York as Newark, Delhi as Faridabad, Paris as Versailles
(269 cells in all). A cell now takes the most populous place inside it and falls back to the
nearest place within 150 km only when it contains none. The landing examples are now nine
cities, at least one per inhabited continent (Phoenix, São Paulo, Madrid, Lagos, Cairo, Delhi,
Beijing, Jakarta, Melbourne).

## D51 — One place for the method; only source in git (2026-12-14)

The app's How it works page is the single description of the method, findings, limitations,
sources and references; the README is a short entry point for developers that links to it.
`docs/methodology.md`, `docs/findings.md` and `docs/data-sources.md` repeated that page (and had
drifted from it), so they are gone. The uncertainty notebook only displayed numbers the pipeline
already computes, so it and its Jupyter dependencies are gone too, along with the static
matplotlib figures it and the old README used. `haven findings` writes the findings fragment the
page loads. Everything the pipeline produces under `data/processed` (rankings, summaries,
validation tables, local QA maps) is rebuilt by `make` and not committed. `docs/` holds only this
log and the README screenshots. `.python-version` and the pre-commit config are gone:
`requires-python` already pins 3.12, and `make lint` runs the same checks.
Config files hold only what the pipeline reads: the config models reject unknown keys, and
fields that were notes (source provider and resolution, per-indicator citation, licence,
aggregation and period, model TCR) are gone. Source citations are shown in the Sources table on
the How it works page, which now replaces the hand-written data references.
