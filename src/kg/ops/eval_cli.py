"""`kg eval` — evaluations that write JSON reports to data/eval/."""

from __future__ import annotations

import json

import typer

from kg.logging import new_run_id

cli_app = typer.Typer(no_args_is_help=True, help="Evaluations (results feed RESULTS.md).")


@cli_app.command("gold-check")
def gold_check() -> None:
    """Run every gold NL→SPARQL query on the current slice; write the review CSV."""
    from kg.agent.evaluate import check_gold, load_benchmark, write_review
    from kg.load.store import open_store

    bench = load_benchmark()
    report = check_gold(open_store(read_only=True), bench)
    flagged = write_review(report, bench)
    bad = [r for r in report if r["status"] != "ok"]
    typer.echo(json.dumps({"questions": len(report), "not_ok": bad, "review_rows": flagged}, indent=2))
    if bad:
        raise typer.Exit(1)


@cli_app.command("agent")
def agent(
    mock: bool = typer.Option(False, help="Deterministic mock LLM (CI smoke)"),
    modes: str = typer.Option("none,ontology,full", help="Ablation modes"),
    limit: int = typer.Option(0, help="Only the first N questions (0 = all)"),
) -> None:
    """NL→SPARQL agent evaluation with ablation; writes data/eval/agent_report.json."""
    from kg.agent.evaluate import evaluate
    from kg.agent.graph import ContextMode
    from kg.agent.llm import get_llm
    from kg.load.store import open_store

    new_run_id()
    allowed: dict[str, ContextMode] = {"none": "none", "ontology": "ontology", "full": "full"}
    selected = tuple(allowed[m.strip()] for m in modes.split(",") if m.strip())
    report = evaluate(
        open_store(read_only=True), get_llm(mock=mock or None), modes=selected, limit=limit or None
    )
    typer.echo(json.dumps({k: v for k, v in report.items() if k not in ("refusals", "tool_items")}, indent=2))


@cli_app.command("er")
def entity_resolution() -> None:
    """Entity-resolution evaluation (ORCID masking)."""
    from kg.link.cli import evaluate as er_eval

    er_eval(out="")


@cli_app.command("labels")
def labels() -> None:
    """Score every label file under docs/labels/ that has been filled in."""
    from kg.link.evaluate import score_labelled_pairs
    from kg.settings import PROJECT_ROOT

    labels_dir = PROJECT_ROOT / "docs" / "labels"
    results: dict[str, object] = {
        "entity_pairs": score_labelled_pairs(labels_dir / "entity_pairs.csv", {}) or "not labelled yet",
    }
    try:
        from kg.enrich.evaluate import score_enrichment_labels

        results["enrichment"] = score_enrichment_labels(labels_dir / "enrichment.csv") or "not labelled yet"
    except ImportError:
        pass
    try:
        from kg.graphrag.judge import calibrate_from_labels

        results["graphrag_judge"] = (
            calibrate_from_labels(labels_dir / "graphrag_judge.csv") or "not labelled yet"
        )
    except ImportError:
        pass
    typer.echo(json.dumps(results, indent=2, default=str))


@cli_app.command("all")
def all_evals(mock: bool = typer.Option(False, help="Mock LLM for LLM-based evaluations")) -> None:
    """Every evaluation that needs no manual labels."""
    entity_resolution()
    agent(mock=mock, modes="none,ontology,full", limit=0)


@cli_app.command("cq-inference")
def cq_inference() -> None:
    """Competency questions with vs without the inferred graph → data/eval/cq_inference.json."""
    from kg.load.store import open_store
    from kg.reason.owl_rl import compare_competency_questions
    from kg.settings import data_dir

    rows = compare_competency_questions(open_store(read_only=True))
    (data_dir("eval") / "cq_inference.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    typer.echo(json.dumps(rows, indent=2))


@cli_app.command("report")
def report(
    out: str = typer.Option("", help="Write markdown here (default: print)"),
    sections: str = typer.Option("", help="Comma-separated subset of sections"),
) -> None:
    """Render RESULTS tables from stored run statistics and evaluation reports."""
    from pathlib import Path

    from kg.ops.report import build, write

    selected = [s.strip() for s in sections.split(",") if s.strip()] or None
    if out:
        typer.echo(str(write(Path(out), selected)))
    else:
        typer.echo(build(selected))


IMPACT_EXAMPLES = [
    # COVID-19 histology series: a data table that other tables depend on / derive from
    "https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.7473756",
    # one software release among ~40 versions of the same concept record
    "https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.3873357",
]


@cli_app.command("impact-examples")
def impact_examples() -> None:
    """Impact analysis for the documented examples → data/eval/impact_examples.json."""
    from kg.impact.analysis import impact
    from kg.load.store import open_store
    from kg.settings import data_dir

    store = open_store(read_only=True)
    out = {iri: impact(iri, max_depth=3, max_results=200, store=store) for iri in IMPACT_EXAMPLES}
    (data_dir("eval") / "impact_examples.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    for iri, result in out.items():
        rings = {r: sum(1 for a in result["affected"] if a["ring"] == r) for r in (1, 2)}
        typer.echo(f"{iri}: {result['count']} affected (ring 1: {rings[1]}, ring 2: {rings[2]})")
