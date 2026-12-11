"""`kg link` commands."""

from __future__ import annotations

import json

import typer

from kg.logging import get_logger, new_run_id
from kg.settings import PROJECT_ROOT, data_dir

cli_app = typer.Typer(no_args_is_help=True, help="Entity resolution: persons and organisations.")
log = get_logger(__name__)


@cli_app.command("run")
def run() -> None:
    """Resolve persons (ORCID exact + blocked rule matching) and organisations."""
    from kg.link.run import run_link

    new_run_id()
    stats = run_link()
    typer.echo(json.dumps(stats))


@cli_app.command("eval")
def evaluate(
    out: str = typer.Option(
        "", help="Write the JSON report here (default: data/eval/entity_resolution.json)"
    ),
) -> None:
    """Mask ORCIDs and measure both matchers; write hard pairs for labelling."""
    from kg.link.evaluate import evaluate_matchers, write_hard_pairs
    from kg.link.model import extract_person_views, load_mapped_graphs

    new_run_id()
    views = extract_person_views(load_mapped_graphs(data_dir("mapped")), split_identified=True)
    report = evaluate_matchers(views)
    production_views = extract_person_views(load_mapped_graphs(data_dir("mapped")))
    report["hard_pairs_written"] = write_hard_pairs(
        production_views, PROJECT_ROOT / "docs" / "labels" / "entity_pairs.csv"
    )
    out_path = data_dir("eval") / "entity_resolution.json" if not out else PROJECT_ROOT / out
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    typer.echo(json.dumps(report, indent=2))


@cli_app.command("eval-labels")
def eval_labels() -> None:
    """Score docs/labels/entity_pairs.csv once the my_label column is filled."""
    from kg.link.evaluate import score_labelled_pairs
    from kg.link.model import extract_person_views, load_mapped_graphs

    views = extract_person_views(load_mapped_graphs(data_dir("mapped")))
    result = score_labelled_pairs(PROJECT_ROOT / "docs" / "labels" / "entity_pairs.csv", views)
    if result is None:
        typer.echo("no labelled rows found in docs/labels/entity_pairs.csv (fill my_label with 0/1)")
        raise typer.Exit(1)
    typer.echo(json.dumps(result, indent=2))
