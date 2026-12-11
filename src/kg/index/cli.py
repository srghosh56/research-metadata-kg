"""`kg index` commands."""

from __future__ import annotations

import json

import typer

cli_app = typer.Typer(no_args_is_help=True, help="Hybrid search index (BM25 + dense, RRF).")


@cli_app.command("run")
def run(
    full: bool = typer.Option(False, help="Rebuild from scratch instead of applying run diffs"),
    mock_embeddings: bool = typer.Option(False, help="Deterministic hash embedder (tests/CI)"),
) -> None:
    """Build or incrementally update the local index (data/index)."""
    from kg.index.build import build_index
    from kg.index.search import get_embedder
    from kg.load.store import open_store

    stats = build_index(open_store(read_only=True), get_embedder(mock=mock_embeddings or None), full=full)
    typer.echo(json.dumps(stats))


@cli_app.command("search")
def search(
    query: str = typer.Argument(help="Search text"),
    mode: str = typer.Option("hybrid", help="bm25 | dense | hybrid"),
    limit: int = typer.Option(10),
    type: str = typer.Option("", help="Facet filter: Dataset | Software | Publication | OtherOutput"),
    mock_embeddings: bool = typer.Option(False),
) -> None:
    """Query the local index."""
    from kg.index.search import LocalIndex, get_embedder

    index = LocalIndex.load(embedder=get_embedder(mock=mock_embeddings or None) if mode != "bm25" else None)
    filters: dict[str, str | int] | None = {"type": type} if type else None
    typer.echo(
        json.dumps(
            [h.as_dict() for h in index.search(query, mode=mode, limit=limit, filters=filters)], indent=2
        )
    )


@cli_app.command("opensearch")
def opensearch(mock_embeddings: bool = typer.Option(False)) -> None:
    """Push all documents to OpenSearch (compose `search` profile)."""
    from kg.index.documents import build_documents
    from kg.index.search import OpenSearchIndex, get_embedder
    from kg.load.store import open_store

    index = OpenSearchIndex(get_embedder(mock=mock_embeddings or None))
    typer.echo(json.dumps({"indexed": index.upsert(build_documents(open_store(read_only=True)))}))


@cli_app.command("eval")
def evaluate_cmd(mock_embeddings: bool = typer.Option(False)) -> None:
    """BM25 vs dense vs hybrid on 50 graph-derived queries → data/eval/search_report.json."""
    from kg.index.evaluate import evaluate
    from kg.index.search import LocalIndex, get_embedder

    index = LocalIndex.load(embedder=get_embedder(mock=mock_embeddings or None))
    typer.echo(json.dumps(evaluate(index), indent=2))
