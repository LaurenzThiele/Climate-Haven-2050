# PROGRESS

Living status file. Read this first when resuming.

## Current phase
Phases 1–8 code complete; waiting for the full 8-model NEX-GDDP-CMIP6 run
(`uv run haven nex --workers 3`, log `data/interim/logs/nex.log`, resumable). A dry run of the
whole chain on the first 3 models (`haven future --partial` → score → uncertainty → analogs →
export) passed every plausibility check, and the web app runs on its output.

## Phase status
| Phase | Status |
|---|---|
| 0 Scaffolding | done (CI green) |
| 1 Grid + baseline slice | done: H3 r4 grid, mask, DEM, population; QA checks pass |
| 2 Future + ensemble | code done; final run waits for NEX (160/240 jobs at 13:25) |
| 3 All indicators | done: 13 indicators, aqueduct / coastal / GAEZ cached |
| 4 Scoring | code done, dry-run OK |
| 5 Uncertainty & validation | code done, dry-run OK (ERA5 r ≥ 0.91 for all four checks) |
| 6 Analogues | code done; novelty reference made separation-aware (D24) |
| 7 Web export | done: gzip assets 13 MB, JS/Python parity test passes |
| 8 Web app | first version runs (desktop, mobile, dark); screenshots pending final data |
| 9 Polish | pending |
| 10 Final audit | pending |

## Remaining steps (in order)
1. When NEX finishes: `uv run haven future && uv run haven score && uv run haven uncertainty &&
   uv run haven analogs && uv run haven export` (or `make export`).
2. Inspect QA figures (`docs/figures/qa`), rankings, analogues; write findings.
3. Commit processed summaries, rankings and `web/public/data` (final data only).
4. Notebook `notebooks/uncertainty_validation.ipynb`, `docs/methodology.md`, `docs/data-sources.md`.
5. Web: findings fragment for the About page, screenshots (`node web/scripts/screenshot.cjs`),
   Pages workflow, web job in CI.
6. README case study, coverage, tag v1.0.0, clean-clone audit, PR into main.
7. Delete the hourly auto-resume scheduled task once the final report is sent.

## Open issues
- Makefile targets `indicators` and `docs` still need their CLI commands.
