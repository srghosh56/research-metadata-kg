"""`kg reason` commands."""

from __future__ import annotations

import json

import typer

from kg.logging import new_run_id

cli_app = typer.Typer(no_args_is_help=True, help="OWL 2 RL materialisation.")


@cli_app.command("run")
def run() -> None:
    """Materialise OWL 2 RL inferences into the inferred named graph."""
    from kg.reason.owl_rl import materialise

    new_run_id()
    typer.echo(json.dumps(materialise()))


@cli_app.command("compare-cq")
def compare_cq() -> None:
    """Competency-question row counts with vs without inference."""
    from kg.reason.owl_rl import compare_competency_questions

    typer.echo(json.dumps(compare_competency_questions(), indent=2))
