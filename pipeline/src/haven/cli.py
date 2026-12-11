"""Command-line entry point: ``uv run haven <command>``."""

from __future__ import annotations

import logging
from typing import Annotated

import typer

app = typer.Typer(help="Climate Haven 2050 pipeline", no_args_is_help=True)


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


if __name__ == "__main__":
    app()
