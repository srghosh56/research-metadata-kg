"""`kg graphrag` commands."""

from __future__ import annotations

import json

import typer

cli_app = typer.Typer(no_args_is_help=True, help="GraphRAG vs vector RAG evaluation.")


@cli_app.command("eval")
def evaluate(
    limit: int = typer.Option(0, help="Only the first N templated questions"),
    no_free_form: bool = typer.Option(False),
    mock: bool = typer.Option(False, help="Mock LLM and hash embeddings (smoke test)"),
    held_out: bool = typer.Option(False, help="New questions, unseen while retrieval was developed"),
) -> None:
    """Templated (gold by SPARQL) + free-form (LLM judge) questions → data/eval/graphrag_report.json."""
    from kg.agent.llm import get_llm
    from kg.graphrag.evaluate import evaluate as run
    from kg.index.search import LocalIndex, get_embedder
    from kg.load.store import open_store

    index = LocalIndex.load(embedder=get_embedder(mock=mock or None))
    report = run(
        open_store(read_only=True),
        index,
        get_llm(mock=mock or None),
        limit=limit or None,
        free_form=not no_free_form,
        held_out=held_out,
    )
    typer.echo(json.dumps(report, indent=2))


@cli_app.command("ask")
def ask(question: str, system: str = typer.Option("graph", help="vector | graph | hybrid")) -> None:
    """Answer one question with one system; prints the answer and citations."""
    from kg.agent.llm import get_llm
    from kg.graphrag.systems import Systems
    from kg.index.search import LocalIndex, get_embedder
    from kg.load.store import open_store

    systems = Systems(open_store(read_only=True), LocalIndex.load(embedder=get_embedder()), get_llm())
    ans = systems.answer(system, question)
    typer.echo(
        json.dumps(
            {"answer": ans.text, "citations": ans.citations, "context_entities": len(ans.context_iris)},
            indent=2,
        )
    )
