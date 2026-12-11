"""`kg validate` commands."""

from __future__ import annotations

import json

import typer

from kg.logging import new_run_id

cli_app = typer.Typer(no_args_is_help=True, help="SHACL validation, quarantine and quality scores.")


@cli_app.command("run")
def run() -> None:
    """Validate all mapped records; quarantine violations; store quality scores."""
    from kg.validate.shacl import run_validation

    new_run_id()
    report = run_validation()
    typer.echo(json.dumps(report, indent=2))


@cli_app.command("curation")
def curation(
    action: str = typer.Argument(help="list | accept | reject"),
    suggestion_id: int = typer.Option(0, "--id", help="Suggestion id for accept/reject"),
    reviewer: str = typer.Option("owner", "--reviewer"),
    reason: str = typer.Option("", "--reason"),
) -> None:
    """Work the curation queue from the command line."""
    from kg.ops import curation as cur

    if action == "list":
        typer.echo(json.dumps(cur.list_suggestions(), indent=2))
    elif action in ("accept", "reject"):
        result = cur.decide(suggestion_id, action == "accept", reviewer, reason or None)
        typer.echo(json.dumps(result))
    else:
        raise typer.BadParameter("action must be list, accept or reject")
