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


if __name__ == "__main__":
    app()
