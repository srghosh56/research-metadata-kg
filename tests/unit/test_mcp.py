"""MCP server: tools are registered and callable in-process."""

from __future__ import annotations

import json
from pathlib import Path

import pyoxigraph as ox

from kg.load.store import EmbeddedStore
from kg.mcp.server import build_server


async def test_mcp_tools(tmp_path: Path) -> None:
    store = EmbeddedStore(tmp_path / "ox")
    store.store.load(
        (Path(__file__).parents[1] / "fixtures" / "sample_graph.trig").read_bytes(), format=ox.RdfFormat.TRIG
    )
    server = build_server(store)
    names = {t.name for t in await server.list_tools()}
    assert names == {
        "search_entities",
        "get_entity",
        "run_sparql",
        "impact",
        "ask_graph",
        "list_curation_suggestions",
    }
    result = await server.call_tool("search_entities", {"query": "numpy"})
    payload = json.loads(result[0].text)  # type: ignore[union-attr]
    assert payload["iri"].endswith("/output/local/numpy")
    sparql = await server.call_tool("run_sparql", {"query": "DELETE WHERE { ?s ?p ?o }"})
    assert "error" in json.loads(sparql[0].text)  # type: ignore[union-attr]
    imp = await server.call_tool("impact", {"iri": "https://w3id.org/rmkg/id/output/local/cblas", "depth": 2})
    assert json.loads(imp[0].text)["count"] >= 2  # type: ignore[union-attr]
