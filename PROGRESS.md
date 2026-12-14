# PROGRESS

Living status file. Read this first when resuming.

## Current phase
Data upgrades (v1.1, branch `claude/data-upgrades-1797044374`): SSP3-7.0 added and six source
upgrades (decisions D28–D39). v1.0 (two scenarios) is on `main`.

## Upgrade status
| Item | Status |
|---|---|
| SSP3-7.0 NEX (8 models × 10 years) | done |
| Aqueduct 4.0 water stress (2050; SSP2-4.5 bridged by warming level) | done |
| Coastal: GTSM 100-yr levels (CDS) + AR6 regional SLR (Zenodo range reads) | done |
| ISIMIP3b crops (food 2050) + burned area (new fire indicator) | done |
| ISIMIP3b runoff vs Aqueduct (evaluation) | done (sign agreement 62 % of cells, 74 % where stress ≥ 2) |
| ERA5 0.25° validation via CDS | **dropped** (D47): the CDS queue never processed the ~500 requests; validation stays on ERA5 1.5° (WeatherBench 2) |
| SSP population 2050 + pressure theme (weight 0) + 2050-population rankings | done |
| ND-GAIN readiness | loader + option done; zip cannot be fetched automatically (bot-trap 403), GDP proxy stays default |
| Rebuild tables/scores/uncertainty/analogues/web, docs, screenshots | done (web payload 18.9 MB; parity reference scores moved to web/tests/fixtures) |
| PR into `main` | merged |

## Remaining steps
1. Regions layer (geoBoundaries ADM1/ADM2): done. Migration and housing analyses were built,
   found weak or null, and removed entirely (D46, D48).
2. Design direction C built into the app: landing question with live findings, answer page (verdict, what changes, climate twin), explore map with Haven, Change and Confidence views. Hexagons are gone from the UI (they remain the computation grid). Done.
