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
| ERA5 0.25° validation via CDS | **pending**: jobs queued at CDS since 03:26 UTC, none started; findings still quote the v1.0 1.5° WeatherBench2 check |
| SSP population 2050 + pressure theme (weight 0) + 2050-population rankings | done |
| ND-GAIN readiness | loader + option done; zip cannot be fetched automatically (bot-trap 403), GDP proxy stays default |
| Rebuild tables/scores/uncertainty/analogues/web, docs, screenshots | done (web payload 18.9 MB; parity reference scores moved to web/tests/fixtures) |
| PR into `main` | open |

## Remaining steps
1. When the CDS queue delivers (`era5_climatology`, log in data/interim/logs/era5.log), run
   `uv run haven uncertainty && haven docs`, update README "Validated" bullet, commit to the PR.
2. Migration analysis and regions layer: done (branch `claude/migration-1797050632`).
3. Housing prices: done for 24 countries (1.68 bn people, 14 sources incl. China, Taiwan, Poland, Norway, France, Netherlands, Ireland, Colombia; `haven housing`, docs/housing.md). Weak result, so docs-only: removed from the app (D46).
   Blocked: France DVF and Portugal INE (hosts reset connections), Census ACS (API key in
   URL), Zillow (licence unreadable). OECD licence to be confirmed by hand.
4. Design direction C built into the app: landing question with live findings, answer page (verdict, what changes, climate twin, migration, house prices), explore map with Migration and Housing views. Hexagons are gone from the UI (they remain the computation grid). Done.
