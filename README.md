# Climate Haven 2050

> **Will your place stay liveable in 2050?**

[![CI](https://github.com/LaurenzThiele/Climate-Haven-2050/actions/workflows/ci.yml/badge.svg)](https://github.com/LaurenzThiele/Climate-Haven-2050/actions/workflows/ci.yml)
[![Code: MIT](https://img.shields.io/badge/code-MIT-green.svg)](LICENSE)

**[Open the map →](https://laurenzthiele.github.io/Climate-Haven-2050/)**
&nbsp;&nbsp;**[How it works →](https://laurenzthiele.github.io/Climate-Haven-2050/about.html)**

![Haven score in 2050 and its change under three scenarios](docs/screenshots/haven-2050.gif)

An open-data pipeline and interactive map that scores the climate liveability of every
inhabited region and district for today (1995–2014) and 2041–2060 under three emissions
scenarios, from 15 indicators (heat, humid heat, comfort, cold, water, drought, extreme rain,
coastal flooding, fire, food) built on an 8-model CMIP6 ensemble and other open datasets, and
says how sure the models are.

The method, the key findings, the limitations and every source with its licence are on the
app's **[How it works](https://laurenzthiele.github.io/Climate-Haven-2050/about.html)** page.

![Landing page: will your place stay liveable in 2050?](docs/screenshots/landing.png)

![The answer for one place: verdict, what changes and climate twin](docs/screenshots/answer-place.png)

![The Change view: how each region's Haven score moves by 2050 under SSP5-8.5](docs/screenshots/explore-change.png)

## Pipeline

```mermaid
flowchart LR
  NEX[NEX-GDDP-CMIP6<br/>8 models, daily, 0.25°] -->|annual indices| DELTA[delta method<br/>median + p10–p90<br/>model agreement]
  AQ[WRI Aqueduct 4.0] --> TAB
  DEM[Copernicus DEM<br/>+ AR6 regional SLR + GTSM] --> TAB
  ISI[ISIMIP3b crops, fire,<br/>SSP population] --> TAB
  GAEZ[FAO GAEZ v4] --> TAB
  POP[HRSL + ISIMIP3b 2020] --> TAB
  NE[Natural Earth] --> GRID[H3 r4 grid<br/>habitability mask] --> TAB
  DELTA --> TAB[15 indicators<br/>today and 2050 × 3 SSPs]
  TAB --> SCORE[pooled percentiles<br/>→ Haven, Change, Combined]
  SCORE --> UNC[rank stability<br/>weight sensitivity]
  ERA[ERA5 reanalysis] --> VAL[validation]
  TAB --> ANA[climate analogues]
  GB[geoBoundaries<br/>ADM1 + ADM2] --> REG[regions<br/>population shares] --> WEB
  SCORE & UNC & ANA --> WEB[gzip typed arrays<br/>+ TopoJSON outlines<br/>< 20 MB] --> APP[static web app<br/>MapLibre + deck.gl]
```


## Run it yourself

Requirements: [uv](https://docs.astral.sh/uv/), Node 22, ~15 GB of free disk and a good
connection. The full rebuild streams ~60 GB of NEX-GDDP-CMIP6 from AWS, plus DEM, GAEZ and
population tiles.

```bash
make setup        # Python (uv) and web (npm) dependencies
make all          # full pipeline -> data/processed, web/public/data, web/dist
make lint test    # ruff, mypy, tsc; pytest + vitest (incl. JS/Python scoring parity)
make web-dev      # http://localhost:5173
```

`make all` runs, in order: `grid → nex → baseline → future → regions → score → uncertainty →
analogs → export → findings → web-build`. Each step caches its outputs. Downloads are verified
against published MD5 checksums or a committed SHA-256 lockfile
([`config/checksums.lock.json`](config/checksums.lock.json)). The NEX step is resumable and
takes about 2 hours on 4 cores (`WORKERS=3`). Every step can be run on its own
(`uv run haven --help`), and plausibility checks stop the build if an indicator looks wrong.

The committed `web/public/data` lets the app build without running the pipeline;
`.github/workflows/pages.yml` deploys it to GitHub Pages on every push to `main`. Enable it once
under *Settings → Pages → Source: GitHub Actions*.

```
config/          indicators, scoring, climate, sources, grid (YAML) and the checksum lockfile
pipeline/src/haven/
  regions.py     geoBoundaries ADM1/ADM2 regions and their population shares of each cell
  grid/          H3 grid, exact-area weights, habitability mask
  sources/       checksummed downloads, NEX index, source registry
  indicators/    daily indices (incl. wet-bulb), NEX jobs, Aqueduct, coastal, GAEZ, population, admin
  ensemble/      delta method, per-model climatologies on H3
  score/         goodness, pooled percentiles, presets, rankings
  validate/      plausibility checks, QA maps (local), uncertainty, ERA5 validation
  analogs/       climate analogues and novelty
  export/        web assets (typed arrays, TopoJSON outlines via mapshaper)
  report/        key findings for the How it works page
web/             Vite + TypeScript app (MapLibre, deck.gl, topojson-client, h3-js)
docs/            decision log (DECISIONS.md) and the README screenshots
```

## Licence

Code: [MIT](LICENSE). Derived data in `web/public/data` inherit the licences of their inputs;
the most restrictive are CC BY-SA 4.0 (NEX-GDDP-CMIP6) and CC BY-NC-SA 3.0 IGO (GAEZ v4). See
[Sources & licences](https://laurenzthiele.github.io/Climate-Haven-2050/about.html#sources)
for the full list and citations.
