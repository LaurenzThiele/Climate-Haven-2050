# PROGRESS

Living status file. Read this first when resuming.

## Current phase
Data upgrades (v1.1, branch `claude/data-upgrades-1797044374`): SSP3-7.0 added and six source
upgrades (decisions D28–D39). v1.0 (two scenarios) is on `main`.

## Upgrade status
| Item | Status |
|---|---|
| SSP3-7.0 NEX (8 models × 10 years) | downloading (resumable: `uv run haven nex`) |
| Aqueduct 4.0 water stress (2050; SSP2-4.5 bridged by warming level) | done |
| Coastal: GTSM 100-yr levels (CDS) + AR6 regional SLR (Zenodo range reads) | done |
| ISIMIP3b crops (food 2050) + burned area (new fire indicator) | downloading (range reads, cached in data/interim/isimip) |
| ISIMIP3b runoff vs Aqueduct (evaluation) | code done; runs in `haven uncertainty` |
| ERA5 0.25° validation via CDS | queued at CDS (daily stats one month per request) |
| SSP population 2050 + pressure theme (weight 0) + 2050-population rankings | done |
| ND-GAIN readiness | loader + option done; zip cannot be fetched automatically (bot-trap 403), GDP proxy stays default |
| Rebuild tables/scores/uncertainty/analogues/web, docs, screenshots, PR | pending |

## Remaining steps
1. Wait for NEX ssp370, ISIMIP and ERA5 caches; then `uv run haven future && haven qa && haven score
   && haven uncertainty && haven analogs && haven export && haven indicators && haven docs`.
2. Check the web payload (< 20 MB) and parity test; regenerate screenshots (`make screenshots`).
3. Update README key findings, docs/findings.md (generated), then `make lint test`, commit, push,
   open the PR into `main`.
