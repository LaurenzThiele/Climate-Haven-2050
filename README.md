# Climate Haven 2050

> **Will your place stay liveable in 2050?**

[![CI](https://github.com/LaurenzThiele/Climate-Haven-2050/actions/workflows/ci.yml/badge.svg)](https://github.com/LaurenzThiele/Climate-Haven-2050/actions/workflows/ci.yml)
[![Code: MIT](https://img.shields.io/badge/code-MIT-green.svg)](LICENSE)

**[Open the map →](https://laurenzthiele.github.io/Climate-Haven-2050/)**
&nbsp;&nbsp;**[How it works →](https://laurenzthiele.github.io/Climate-Haven-2050/about.html)**

![Haven score in 2050 and its change under three scenarios](screenshots/haven-2050.gif)

An open-data pipeline and interactive map that scores the climate liveability of every
inhabited region and district for today (1995–2014) and 2041–2060 under three emissions
scenarios, from 15 indicators (heat, humid heat, comfort, cold, water, drought, extreme rain,
coastal flooding, fire, food) built on an 8-model CMIP6 ensemble and other open datasets, and
says how sure the models are.

The method, the key findings, the limitations and every source with its licence are on the
app's **[How it works](https://laurenzthiele.github.io/Climate-Haven-2050/about.html)** page.

![Landing page: will your place stay liveable in 2050?](screenshots/landing.png)

![The answer for one place: verdict, what changes and climate twin](screenshots/answer-place.png)

![The Change view: how each region's Haven score moves by 2050 under SSP5-8.5](screenshots/explore-change.png)

## How the pipeline works

The pipeline turns raw climate and environmental data into scores for every region. The app only
reads its result, the files in `web/public/data`, which are committed, so you can work on the app
without running the pipeline. Each row is one `make` target, run in this order:

| Step | What it does | Data it brings in |
|---|---|---|
| 1. `grid` | Divides the land into about 76,000 equal-area cells of ~1,770 km² (H3) and drops cells that are mostly water, ice or above 4,000 m | Natural Earth, Copernicus elevation |
| 2. `nex` | Downloads daily climate from 8 climate models and counts, for each year, things like hot days, frost days and the longest dry spell. Takes about 2 hours | NASA NEX-GDDP-CMIP6 |
| 3. `baseline`, `future` | Averages every dataset over each cell: the 15 indicators for today (1995–2014) and for 2041–2060 under 3 emissions scenarios, with the spread between models. Plausibility checks stop the build if a value looks wrong | Aqueduct (water), sea level and storm tides (coast), GAEZ and ISIMIP (food, fire), HRSL and ISIMIP (population) |
| 4. `regions` | Links cells to regions and districts, by how many people of each region live in each cell | geoBoundaries |
| 5. `score` | Turns the indicators into the Haven score (0–100), the Change by 2050 and the rankings, using the weights in `config/scoring.yaml` | |
| 6. `uncertainty` | Measures how much the results depend on the climate model and on the weights, and checks the models against observed climate | ERA5, ISIMIP runoff |
| 7. `analogs` | Finds, for every cell, the place whose climate today is most like that cell's 2050 climate | |
| 8. `export` | Packs everything into compact files for the app (under 20 MB) | |
| 9. `findings` | Writes the key-findings text on the How it works page | |

The browser then recomputes the scores itself when you change the weights; a test keeps the
browser and Python versions identical.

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

`make all` runs the steps above and builds the app. Each step caches its outputs. Downloads are verified
against published MD5 checksums or a committed SHA-256 lockfile
([`config/checksums.lock.json`](config/checksums.lock.json)). The `nex` step can be resumed
and uses `WORKERS=3` processes by default. Every step can be run on its own
(`uv run haven score`; `make score` also runs the steps before it).

`.github/workflows/pages.yml` deploys the app to GitHub Pages on every push to `main`. Enable it once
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
screenshots/     the README screenshots (`make screenshots`)
```

## Licence

Code: [MIT](LICENSE). Derived data in `web/public/data` inherit the licences of their inputs;
the most restrictive are CC BY-SA 4.0 (NEX-GDDP-CMIP6) and CC BY-NC-SA 3.0 IGO (GAEZ v4). See
[Sources & licences](https://laurenzthiele.github.io/Climate-Haven-2050/about.html#sources)
for the full list and citations.
