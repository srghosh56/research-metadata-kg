"""`kg load` commands."""

from __future__ import annotations

import json

import typer

from kg.logging import current_run_id, new_run_id

cli_app = typer.Typer(no_args_is_help=True, help="Load named graphs with provenance; dumps and diffs.")


@cli_app.command("run")
def run() -> None:
    """Load validated mapped records into the SPARQL store (idempotent)."""
    from kg.load.run import run_load, write_run_diff

    new_run_id()
    counts = run_load()
    diff_path = write_run_diff(current_run_id())
    typer.echo(json.dumps({**counts, "diff": str(diff_path)}))


@cli_app.command("dump")
def dump_cmd() -> None:
    """Write an N-Quads dump of the whole store."""
    from kg.load.run import dump

    typer.echo(str(dump()))


@cli_app.command("compare-replica")
def compare_replica(
    url: str = typer.Option("http://localhost:7001", help="SPARQL endpoint of the read replica (QLever)"),
    repeats: int = typer.Option(5),
) -> None:
    """Run the example queries on Oxigraph and the replica: equality + latency."""
    from kg.load.replica import compare
    from kg.load.store import open_store

    typer.echo(json.dumps(compare(open_store(read_only=True), url, repeats), indent=2))
