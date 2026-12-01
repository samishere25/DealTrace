"""The `dealtrace` command line. Later phases add seed, verify, rules, legal and ml commands."""

from __future__ import annotations

import typer

from app.core.config import APP_VERSION

app = typer.Typer(name="dealtrace", help="DealTrace backend commands.", no_args_is_help=True)


@app.command()
def version() -> None:
    """Print the backend version."""
    typer.echo(APP_VERSION)


@app.callback()
def main() -> None:
    """DealTrace backend commands."""


if __name__ == "__main__":
    app()
