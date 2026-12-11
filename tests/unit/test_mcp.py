"""MCP server: tools are registered and callable in-process."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyoxigraph as ox

from kg.load.store import EmbeddedStore
from kg.mcp.server import build_server


def _payload(result: Any) -> Any:
    """The JSON a tool returned: `call_tool` gives (content, structured content)."""
    content = result[0] if isinstance(result, tuple) else result
    return json.loads(content[0].text)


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
    payload = _payload(result)
    assert payload["iri"].endswith("/output/local/numpy")
    sparql = await server.call_tool("run_sparql", {"query": "DELETE WHERE { ?s ?p ?o }"})
    assert "error" in _payload(sparql)
    imp = await server.call_tool("impact", {"iri": "https://w3id.org/rmkg/id/output/local/cblas", "depth": 2})
    assert _payload(imp)["count"] >= 2
