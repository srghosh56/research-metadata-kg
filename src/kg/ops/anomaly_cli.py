"""`kg anomalies` commands."""

from __future__ import annotations

import json

import typer

cli_app = typer.Typer(no_args_is_help=True, help="Anomaly detection on run statistics and quality history.")


@cli_app.command("run")
def run() -> None:
    """Flag anomalous weeks in the real history (robust z) → data/eval/anomalies_current.json."""
    from kg.ops.anomaly import build_history, detect_current

    alerts = detect_current(build_history())
    typer.echo(json.dumps({"alerts": len(alerts), "latest": alerts[-5:]}, indent=2))


@cli_app.command("eval")
def evaluate() -> None:
    """Inject synthetic incidents into a copy of the history; precision/recall/delay per detector."""
    from kg.ops.anomaly import build_history
    from kg.ops.anomaly import evaluate as run_eval

    typer.echo(json.dumps(run_eval(build_history()), indent=2))
