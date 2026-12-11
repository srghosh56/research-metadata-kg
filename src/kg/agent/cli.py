"""`kg agent` commands."""

from __future__ import annotations

import json

import typer

cli_app = typer.Typer(no_args_is_help=True, help="Ask the graph in natural language.")


@cli_app.command("ask")
def ask(
    question: str = typer.Argument(help="Question about the graph"),
    mode: str = typer.Option("full", help="Context: none | ontology | full"),
    mock: bool = typer.Option(False, help="Use the deterministic mock LLM"),
) -> None:
    """Answer a question with generated SPARQL (or impact / curation tools)."""
    from kg.agent.graph import GraphAgent
    from kg.agent.llm import get_llm

    agent = GraphAgent(llm=get_llm(mock=mock or None), mode=mode)  # type: ignore[arg-type]
    result = agent.ask(question)
    typer.echo(json.dumps(result.as_dict(), indent=2, default=str))
