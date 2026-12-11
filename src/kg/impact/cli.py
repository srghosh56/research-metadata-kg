"""`kg impact` commands."""

from __future__ import annotations

import json

import typer

cli_app = typer.Typer(no_args_is_help=True, help="Change-impact analysis.")


@cli_app.command("show")
def show(
    iri: str = typer.Argument(help="Entity IRI to start from"),
    depth: int = typer.Option(0, help="Max hops (0 = config default)"),
    limit: int = typer.Option(0, help="Max results (0 = config default)"),
    no_second_ring: bool = typer.Option(False, help="Skip shared creator/organisation ring"),
) -> None:
    """Affected entities ranked by path length and link type, each with its path."""
    from kg.impact.analysis import impact

    result = impact(iri, max_depth=depth or None, max_results=limit or None, second_ring=not no_second_ring)
    typer.echo(json.dumps(result, indent=2))


@cli_app.command("changes")
def changes(
    iri: str = typer.Argument(help="Entity IRI"),
    since: str = typer.Option("", help="Run id; show changes after it"),
) -> None:
    """What changed for an entity since run N (from the per-run graph diffs)."""
    from kg.impact.analysis import changes_since

    typer.echo(json.dumps(changes_since(iri, since or None), indent=2))
