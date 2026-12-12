# Climate Haven 2050 — one command rebuilds everything: `make all`
SHELL := /bin/bash
UV ?= uv
RUN := $(UV) run
WORKERS ?= 3

.PHONY: help setup lint format typecheck test coverage all grid nex baseline future indicators \
        regions score uncertainty analogs export docs web web-dev web-build screenshots clean

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-14s %s\n",$$1,$$2}'

setup:  ## Install Python and web dependencies
	$(UV) sync
	cd web && npm ci

lint:  ## Ruff lint + format check + mypy + TypeScript type-check
	$(RUN) ruff check .
	$(RUN) ruff format --check .
	$(RUN) mypy
	cd web && npm run typecheck

format:  ## Auto-format
	$(RUN) ruff format .
	$(RUN) ruff check --fix .

test:  ## Unit tests (offline): pipeline + web (incl. JS/Python scoring parity)
	$(RUN) pytest -m "not network"
	cd web && npm test

coverage:  ## Tests with coverage report (docs/coverage.txt)
	$(RUN) pytest -m "not network" --cov=haven --cov-report=term --cov-report=xml | tee docs/coverage.txt

grid:  ## H3 land grid + habitability mask
	$(RUN) haven grid

nex:  ## Stream NEX-GDDP-CMIP6 and compute annual indices (long; resumable)
	$(RUN) haven nex --workers $(WORKERS)

baseline: grid nex  ## Baseline indicators on H3 -> data/processed/h3_r4_baseline.parquet
	$(RUN) haven baseline

future: baseline  ## Ensemble deltas -> data/processed/h3_r4_future.parquet
	$(RUN) haven future

indicators: future  ## docs/data-sources.md from the source + indicator registries
	$(RUN) haven indicators

regions: future  ## geoBoundaries ADM1/ADM2 regions + net migration 2000–2019 on the grid
	$(RUN) haven regions

score: indicators regions  ## Scoring model + rankings
	$(RUN) haven score

uncertainty: score  ## Model + weight uncertainty, validation
	$(RUN) haven uncertainty

analogs: score  ## Climate analogues
	$(RUN) haven analogs

export: score uncertainty analogs  ## Web assets
	$(RUN) haven export

docs: export  ## Figures, data-sources page, notebook, migration analysis
	$(RUN) haven docs
	$(RUN) haven migration

web-build: ## Build the static web app (web/dist)
	cd web && npm ci && npm run build

web-dev:  ## Vite dev server
	cd web && npm run dev

screenshots:  ## App screenshots into docs/figures/app (needs `make web-dev` running)
	node web/scripts/screenshot.cjs http://localhost:5173/

all: docs web-build  ## Full rebuild (pipeline + web)

clean:  ## Remove derived data (keeps raw download cache)
	rm -rf data/interim/* data/processed/h3_*.parquet web/dist
