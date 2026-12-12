"""Command-line entry point: ``uv run haven <command>``."""

from __future__ import annotations

import logging
from typing import Annotated

import typer

app = typer.Typer(help="Climate Haven 2050 pipeline", no_args_is_help=True)
log = logging.getLogger("haven")


@app.callback()
def _setup(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


@app.command("nex")
def nex(
    workers: int = 3,
    model: Annotated[list[str] | None, typer.Option(help="Restrict to these models")] = None,
) -> None:
    """Stream NEX-GDDP-CMIP6 daily data and compute annual indices (resumable)."""
    from haven.indicators.nex_job import run_all

    run_all(workers=workers, models=model)


@app.command("grid")
def grid() -> None:
    """Build the H3 land grid and habitability mask."""
    from haven.grid.build import build_grid

    build_grid()


@app.command("baseline")
def baseline(
    partial: Annotated[bool, typer.Option(help="Use whatever NEX years are available")] = False,
) -> None:
    """Baseline indicator table (h3_r4_baseline.parquet) + QA."""
    from haven.tables import build_tables
    from haven.validate.qa import run_qa

    build_tables(include_future=False, allow_partial=partial)
    run_qa(include_future=False)


@app.command("future")
def future(
    partial: Annotated[bool, typer.Option(help="Use whatever NEX years are available")] = False,
) -> None:
    """Baseline + future ensemble tables for every registered indicator + QA."""
    from haven.tables import build_tables
    from haven.validate.qa import run_qa

    build_tables(include_future=True, allow_partial=partial)
    run_qa(include_future=True)


@app.command("qa")
def qa(include_future: bool = True) -> None:
    """Re-run QA figures, summary statistics and plausibility checks."""
    from haven.validate.qa import run_qa

    run_qa(include_future=include_future)


@app.command("regions")
def regions() -> None:
    """geoBoundaries ADM1/ADM2 regions and observed net migration (Niva et al.) on the grid."""
    import pandas as pd

    from haven.regions import build_regions, migration_cells
    from haven.tables import BASELINE_PATH

    base = pd.read_parquet(BASELINE_PATH)
    build_regions(base)
    migration_cells(base)


@app.command("migration")
def migration() -> None:
    """Observed net migration 2000–2019 vs Haven scores: docs/migration.md and figures."""
    from haven.report.migration import run_migration

    run_migration()


@app.command("housing")
def housing() -> None:
    """Local house prices on the grid and vs Haven scores: docs/housing.md and figures."""
    import pandas as pd

    from haven.housing import build_housing
    from haven.report.housing import run_housing
    from haven.tables import BASELINE_PATH

    build_housing(pd.read_parquet(BASELINE_PATH))
    run_housing()


@app.command("score")
def score() -> None:
    """Scoring model, presets and rankings."""
    from haven.score.pipeline import run_scoring

    run_scoring()


@app.command("uncertainty")
def uncertainty() -> None:
    """Rank stability, indicator correlations, ERA5 validation, Aqueduct-vs-ISIMIP evaluation."""
    from haven.validate.era5 import run_validation
    from haven.validate.uncertainty import run_uncertainty
    from haven.validate.water_isimip import run_water_evaluation

    run_uncertainty()
    run_validation()
    run_water_evaluation()


@app.command("analogs")
def analogs() -> None:
    """Climate analogues for every habitable cell."""
    from haven.analogs.match import run_analogs

    run_analogs()


@app.command("export")
def export() -> None:
    """Compact web assets in web/public/data."""
    from haven.export.web import run_export

    run_export()


@app.command("indicators")
def indicators() -> None:
    """Regenerate docs/data-sources.md from the source and indicator registries."""
    from haven.report.sources_doc import write_sources_doc

    log.info("wrote %s", write_sources_doc())


@app.command("docs")
def docs(
    notebook: Annotated[bool, typer.Option(help="Execute the uncertainty notebook")] = True,
) -> None:
    """Methodology figures, findings (docs + web) and the executed uncertainty notebook."""
    import subprocess

    from haven.paths import REPO_ROOT
    from haven.report.figures import write_figures
    from haven.report.findings import write_findings
    from haven.report.sources_doc import write_sources_doc

    write_sources_doc()
    write_figures()
    write_findings()
    if notebook:
        nb = REPO_ROOT / "notebooks" / "uncertainty_validation.ipynb"
        subprocess.run(
            ["jupyter", "nbconvert", "--to", "notebook", "--execute", "--inplace", str(nb)],
            check=True,
        )


if __name__ == "__main__":
    app()
