# PROGRESS

Living status file. Read this first when resuming.

## Current phase
Phase 10 (final audit). Full 8-model run complete (240/240 NEX jobs, 14:10 UTC); all tables,
scores, uncertainty, analogues, web data, figures, findings and notebook regenerated from it.

## Phase status
| Phase | Status |
|---|---|
| 0 Scaffolding | done (CI green) |
| 1 Grid + baseline slice | done: H3 r4 grid, mask, DEM, population; QA checks pass |
| 2 Future + ensemble | done (8 models, all checks pass) |
| 3 All indicators | done: 13 indicators, aqueduct / coastal / GAEZ cached |
| 4 Scoring | done |
| 5 Uncertainty & validation | done (ERA5 r ≥ 0.91; notebook executed) |
| 6 Analogues | done |
| 7 Web export | done: gzip assets 13 MB, JS/Python parity test passes |
| 8 Web app | done; screenshots + GIF in docs/figures/app |
| 9 Polish | done: README case study, findings, coverage (40 %, docs/coverage.txt) |
| 10 Final audit | in progress |

## Remaining steps
1. Clean-clone audit (lint, tests, build, export reproducibility).
2. Tag v1.0.0, open the PR into main, delete the auto-resume scheduled task, final report.
