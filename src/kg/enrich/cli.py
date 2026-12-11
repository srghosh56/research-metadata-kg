"""`kg enrich` commands."""

from __future__ import annotations

import json

import typer

from kg.index.documents import SearchDoc

cli_app = typer.Typer(
    no_args_is_help=True, help="Subject classification and LLM enrichment (human-reviewed)."
)


def _docs() -> list[SearchDoc]:
    from kg.index.search import LocalIndex

    index = LocalIndex.load()
    if not index.docs:
        raise typer.BadParameter("search index is empty; run `kg index run --full` first")
    return list(index.docs.values())


@cli_app.command("run")
def run(
    limit: int = typer.Option(100, help="Max suggestions to create"),
    mock: bool = typer.Option(False, help="Deterministic mock LLM"),
) -> None:
    """Propose subjects for records without subjects → pending curation suggestions."""
    from kg.agent.llm import get_llm
    from kg.enrich.evaluate import propose

    try:
        n = propose(_docs(), get_llm(mock=mock or None), limit=limit)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(json.dumps({"suggestions": n}))


@cli_app.command("eval")
def evaluate(
    sample: int = typer.Option(100, help="Held-out records scored with the LLM approaches"),
    no_llm: bool = typer.Option(False, help="Classifier only"),
    mock: bool = typer.Option(False),
) -> None:
    """Hide subjects on held-out records; P@k / R@k for classifier, LLM and hybrid."""
    from kg.agent.llm import get_llm
    from kg.enrich.evaluate import evaluate as run_eval

    llm = None if no_llm else get_llm(mock=mock or None)
    try:
        report = run_eval(_docs(), llm, llm_sample=sample)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(json.dumps(report, indent=2))
