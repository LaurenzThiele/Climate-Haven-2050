# Climate Haven 2050

> **Where on Earth will life be most stable and liveable around 2050, and how sure can we be?**

[![CI](https://github.com/LaurenzThiele/Climate-Haven-2050/actions/workflows/ci.yml/badge.svg)](https://github.com/LaurenzThiele/Climate-Haven-2050/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](pyproject.toml)
[![Code: MIT](https://img.shields.io/badge/code-MIT-green.svg)](LICENSE)
[![Data: CC BY-SA / BY-NC-SA](https://img.shields.io/badge/derived%20data-CC%20BY--SA%20%2F%20BY--NC--SA-orange.svg)](docs/data-sources.md)

**[Open the interactive map →](https://laurenzthiele.github.io/Climate-Haven-2050/)**

![Haven score today, in 2050, its change and model confidence (SSP5-8.5)](docs/figures/app/haven-2050.gif)

Climate Haven 2050 is an open-data pipeline and an interactive map. It scores the climate
liveability of every inhabited hexagon on Earth (76,186 cells of ~1,770 km²) for **today
(1995–2014)** and for **2041–2060** under **SSP2-4.5** and **SSP5-8.5**. It combines 13
indicators (heat stress, humid heat, comfort, cold, water stress, drought, extreme rain,
coastal flooding, fire weather and crop suitability) from an **8-model CMIP6 ensemble** and five
other open datasets. Every number comes with an honest answer to *how sure can we be?*: model
agreement, rank stability across models, sensitivity to the subjective weights, and a validation
against ERA5 reanalysis.

<!-- FINDINGS -->

## What you can do in the app

| | |
|---|---|
| **Three views** | *Haven score* (0–100, today or 2050), *Change* (red = less liveable) and *Confidence* (share of the 8 models that agree on the direction of change) |
| **Scenarios** | SSP2-4.5 (intermediate, near current policies) and SSP5-8.5 (high-end stress test) |
| **Your priorities** | Presets *Balanced*, *Escape the heat*, *Water security* and *Coastal safety*, or your own theme weights. All scores are recomputed in the browser |
| **Rankings** | Places (≥ 50,000 people), regions and countries (population-weighted), and the largest declines |
| **Any place** | Today vs 2050 for every indicator with the model range, rank stability, and its **climate analogue**: the place whose climate today most resembles this place's 2050 climate |

![Desktop view: Haven score 2050 with rankings and cell details](docs/figures/app/desktop-haven-2050.png)

## How it works

```mermaid
flowchart LR
  NEX[NEX-GDDP-CMIP6<br/>8 models · daily · 0.25°] -->|annual indices| DELTA[delta method<br/>median + p10–p90<br/>model agreement]
  AQ[WRI Aqueduct] --> TAB
  DEM[Copernicus DEM<br/>+ AR6 sea level] --> TAB
  GAEZ[FAO GAEZ v4] --> TAB
  POP[HRSL + WorldCover] --> TAB
  NE[Natural Earth] --> GRID[H3 r4 grid<br/>habitability mask] --> TAB
  DELTA --> TAB[13 indicators<br/>today · 2050 × 2 SSPs]
  TAB --> SCORE[pooled percentiles<br/>→ Haven · Change · Combined]
  SCORE --> UNC[rank stability<br/>weight sensitivity]
  ERA[ERA5 / WeatherBench2] --> VAL[validation]
  TAB --> ANA[climate analogues]
  SCORE & UNC & ANA --> WEB[gzip typed arrays<br/>~13 MB] --> APP[static web app<br/>MapLibre + deck.gl]
```

1. **Grid.** H3 resolution 4 hexagons. A cell is scored if it has ≥ 10 % land, ≤ 50 % ice,
   mean elevation ≤ 4,000 m and lies north of 60° S. All rasters are aggregated with exact
   area weights.
2. **Climate.** Daily NASA NEX-GDDP-CMIP6 for 8 models chosen to avoid the "hot model" problem
   (ECS 1.9–4.7 °C). Files are streamed and checksum-verified, reduced to annual indices for 10
   of the 20 years per period, and deleted. Each model's 2050 change is measured against its
   **own** historical run (delta method). Ensemble median, 10th–90th percentile and sign
   agreement are kept.
3. **Other hazards.** Water stress (Aqueduct projections), coastal exposure (bathtub model on the
   90 m Copernicus DEM with IPCC AR6 sea-level rise), crop suitability (GAEZ v4, 5 GCMs),
   population (Meta HRSL with an ESA WorldCover fallback).
4. **Scores.** Indicators become pooled percentile ranks across today *and* 2050, so both
   periods share one scale. Theme weights give the **Haven** score; **Change** = 2050 − today;
   the **Combined** ranking score is 70 % Haven 2050 + 30 % Change rank.
5. **Uncertainty.** Per-model recomputation (confidence and rank stability), 1,000 Dirichlet
   weightings, ERA5 validation, and an indicator correlation check, in
   [the notebook](notebooks/uncertainty_validation.ipynb).
6. **Web.** The tables are exported as quantised, gzip-compressed typed arrays (~13 MB). The
   browser re-implements the scoring model, and a CI parity test keeps it identical to Python.

Full details: **[docs/methodology.md](docs/methodology.md)** ·
decisions and fallbacks: **[docs/DECISIONS.md](docs/DECISIONS.md)** ·
sources and licences: **[docs/data-sources.md](docs/data-sources.md)**.

## Run it yourself

Requirements: [uv](https://docs.astral.sh/uv/), Node 22, ~15 GB of free disk and a good
connection. The full rebuild streams ~60 GB of NEX-GDDP-CMIP6 from AWS, plus DEM, GAEZ and
population tiles.

```bash
make setup        # Python (uv) and web (npm) dependencies
make all          # full pipeline -> data/processed, docs/figures, web/public/data, web/dist
make lint test    # ruff, mypy, tsc; pytest + vitest (incl. JS/Python scoring parity)
make web-dev      # http://localhost:5173
```

`make all` runs, in order: `grid → nex → baseline → future → indicators → score → uncertainty
→ analogs → export → docs → web-build`. Each step caches its outputs. Downloads are verified
against published MD5 checksums or a committed SHA-256 lockfile
([`config/checksums.lock.json`](config/checksums.lock.json)). The NEX step is resumable and
takes about 2 hours on 4 cores (`WORKERS=3`). Every step can be run on its own
(`uv run haven --help`), and plausibility checks stop the build if an indicator looks wrong.

The committed `web/public/data` lets the app build without running the pipeline;
`.github/workflows/pages.yml` deploys it to GitHub Pages on every push to `main`. Enable it once
under *Settings → Pages → Source: GitHub Actions*.

```
config/          indicators.yaml · scoring.yaml · climate.yaml · sources.yaml · grid.yaml
pipeline/src/haven/
  grid/          H3 grid, exact-area weights, habitability mask
  sources/       checksummed downloads, NEX index, source registry
  indicators/    daily indices (incl. wet-bulb), NEX jobs, Aqueduct, coastal, GAEZ, population, admin
  ensemble/      delta method, per-model climatologies on H3
  score/         goodness, pooled percentiles, presets, rankings
  validate/      QA maps and plausibility checks, uncertainty, ERA5 validation
  analogs/       climate analogues and novelty
  export/        web assets
  report/        data-sources page, figures, findings
web/             Vite + TypeScript app (MapLibre, deck.gl, h3-js)
notebooks/       uncertainty_validation.ipynb
docs/            methodology, decisions, findings, data sources, figures
```

## Limitations

This is a **climate and environment** index, not a guide to where to live. It leaves out
governance, economy, health care, conflict and migration rules, which usually matter more.
Within its scope:

* GCMs are coarse even after downscaling: no urban heat islands, and mountains and coasts are
  smoothed.
* Tropical cyclones and storm surges are not modelled. Coastal exposure uses global-mean
  sea-level rise and a uniform 2 m extreme-water allowance, without subsidence or defences.
* Water stress (Aqueduct 2015) and crop suitability (GAEZ v4) come from CMIP5-era projections
  whose scenarios are mapped onto the SSPs.
* Hexagons straddle coasts and borders, and weights are subjective (hence the presets and the
  sensitivity analysis).
* Several inputs are share-alike or non-commercial (NEX-GDDP-CMIP6 CC BY-SA 4.0, GAEZ CC
  BY-NC-SA 3.0 IGO), and the derived scores inherit those terms.

See [docs/methodology.md](docs/methodology.md#8-limitations) for the full list and the
**optional upgrades** (ISIMIP, regional AR6 sea level, Aqueduct 4.0, ND-GAIN, SSP population),
which were not reachable from the build environment.

## Licence and attribution

Code: [MIT](LICENSE). Derived data in `data/processed` and `web/public/data` inherit the
licences of their inputs. The most restrictive are CC BY-SA 4.0 (NEX-GDDP-CMIP6) and CC BY-NC-SA
3.0 IGO (GAEZ v4). Please cite NASA NEX-GDDP-CMIP6 (Thrasher et al. 2022), WRI Aqueduct, FAO/IIASA
GAEZ v4, Copernicus DEM (© DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018,
provided under COPERNICUS by the European Union and ESA), Meta/CIESIN HRSL, ESA WorldCover,
ERA5 (Copernicus Climate Change Service) and Natural Earth. See
[docs/data-sources.md](docs/data-sources.md).
