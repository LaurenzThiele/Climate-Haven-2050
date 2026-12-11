# Climate Haven 2050 — one command rebuilds everything: `make all`
SHELL := /bin/bash
UV ?= uv
RUN := $(UV) run
WORKERS ?= 3

.PHONY: help setup lint format typecheck test coverage all grid nex baseline future indicators \
        score uncertainty analogs export docs web web-dev web-build clean

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-14s %s\n",$$1,$$2}'

setup:  ## Install Python and web dependencies
	$(UV) sync
	cd web && npm ci

lint:  ## Ruff lint + format check + mypy
	$(RUN) ruff check .
	$(RUN) ruff format --check .
	$(RUN) mypy

format:  ## Auto-format
	$(RUN) ruff format .
	$(RUN) ruff check --fix .

test:  ## Unit tests (offline)
	$(RUN) pytest -m "not network"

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

indicators: future  ## All remaining indicators + docs/data-sources.md
	$(RUN) haven indicators

score: indicators  ## Scoring model + rankings
	$(RUN) haven score

uncertainty: score  ## Model + weight uncertainty, validation
	$(RUN) haven uncertainty

analogs: score  ## Climate analogues
	$(RUN) haven analogs

export: score uncertainty analogs  ## Web assets
	$(RUN) haven export

docs: export  ## Figures, data-sources page, notebook
	$(RUN) haven docs

web-build: ## Build the static web app (web/dist)
	cd web && npm ci && npm run build

web-dev:
	cd web && npm run dev

all: docs web-build  ## Full rebuild (pipeline + web)

clean:  ## Remove derived data (keeps raw download cache)
	rm -rf data/interim/* data/processed/h3_*.parquet web/dist
