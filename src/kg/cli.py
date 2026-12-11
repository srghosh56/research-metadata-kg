"""Top-level CLI. Every command is idempotent: a second run with the same
inputs leaves the stores in the same state."""

from __future__ import annotations

import typer

from kg import logging as kglog

app = typer.Typer(no_args_is_help=True, help="Research metadata knowledge graph pipeline.")


@app.callback()
def _init() -> None:
    kglog.configure()


def _register() -> None:
    """Import subcommand modules lazily so optional extras stay optional."""
    for module, name in [
        ("kg.harvest.cli", "harvest"),
        ("kg.map.cli", "map"),
        ("kg.link.cli", "link"),
        ("kg.validate.cli", "validate"),
        ("kg.load.cli", "load"),
        ("kg.reason.cli", "reason"),
        ("kg.impact.cli", "impact"),
        ("kg.agent.cli", "agent"),
        ("kg.mcp.cli", "mcp"),
        ("kg.index.cli", "index"),
        ("kg.project.cli", "project"),
        ("kg.enrich.cli", "enrich"),
        ("kg.graphrag.cli", "graphrag"),
        ("kg.ops.cli", "pipeline"),
        ("kg.ops.eval_cli", "eval"),
        ("kg.ops.anomaly_cli", "anomalies"),
    ]:
        try:
            mod = __import__(module, fromlist=["cli_app"])
            app.add_typer(mod.cli_app, name=name)
        except ImportError:
            # The extra providing this module is not installed; the command
            # simply does not appear.
            continue


_register()

if __name__ == "__main__":
    app()
