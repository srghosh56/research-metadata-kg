"""MCP server exposing the knowledge graph to MCP clients (stdio or SSE).

All tools are read-only: curation suggestions can be listed through MCP but
only decided through the authenticated REST API.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from kg.load.guard import GuardError, guard, run_with_timeout
from kg.load.store import GraphStore, open_query_store

_STATE: dict[str, Any] = {"store": None, "index": None, "agent": None}


def _store() -> GraphStore:
    if _STATE["store"] is None:
        _STATE["store"] = open_query_store()
    store: GraphStore = _STATE["store"]
    return store


def build_server(store: GraphStore | None = None) -> FastMCP:
    if store is not None:
        _STATE.update({"store": store, "index": None, "agent": None})
    mcp = FastMCP(
        "research-metadata-kg",
        instructions=(
            "Knowledge graph of open research outputs (datasets, software, publications), their creators, "
            "organisations and subjects. Resolve names with search_entities, then use get_entity, impact or "
            "run_sparql (read-only). ask_graph answers natural-language questions."
        ),
    )

    @mcp.tool()
    def search_entities(query: str, limit: int = 10) -> list[dict[str, Any]]:
        """Find entities (outputs, people, organisations, subjects) by name or title."""
        from kg.agent.tools import EntityIndex

        if _STATE["index"] is None:
            _STATE["index"] = EntityIndex(_store())
        return [h.as_dict() for h in _STATE["index"].search(query, limit=max(1, min(limit, 50)))]

    @mcp.tool()
    def get_entity(iri: str) -> dict[str, Any]:
        """All statements about an entity IRI, outgoing and incoming."""
        from kg.agent.tools import Tools

        return Tools(_store()).get_entity(iri)

    @mcp.tool()
    def run_sparql(query: str) -> dict[str, Any]:
        """Run a read-only SPARQL SELECT/ASK query (guarded; LIMIT enforced)."""
        try:
            guarded = guard(query, limit=500)
        except GuardError as exc:
            return {"error": str(exc)}
        rows = run_with_timeout(lambda: _store().query(guarded.sparql), 20)
        return {"query": guarded.sparql, "count": len(rows), "rows": rows}

    @mcp.tool()
    def impact(iri: str, depth: int = 3) -> dict[str, Any]:
        """Entities affected if the given entity changes, each with its explaining path."""
        from kg.impact.analysis import impact as run_impact

        return run_impact(iri, max_depth=max(1, min(depth, 6)), max_results=100, store=_store())

    @mcp.tool()
    def ask_graph(question: str) -> dict[str, Any]:
        """Answer a natural-language question; returns the answer, SPARQL and citations."""
        from kg.agent.graph import GraphAgent

        if _STATE["agent"] is None:
            _STATE["agent"] = GraphAgent(store=_store())
        result = _STATE["agent"].ask(question)
        return {
            "answer": result.answer,
            "sparql": result.sparql,
            "citations": result.citations,
            "intent": result.intent,
        }

    @mcp.tool()
    def list_curation_suggestions(status: str = "pending", limit: int = 50) -> list[dict[str, Any]]:
        """Curation suggestions awaiting (or past) human review. Read-only."""
        from kg.ops.curation import list_suggestions

        if status not in {"pending", "accepted", "rejected"}:
            status = "pending"
        return list_suggestions(status, max(1, min(limit, 200)))

    return mcp
