"""SPARQL store access.

Two backends behind one interface:
- embedded pyoxigraph under data/oxigraph/ (default; no services needed);
- a remote Oxigraph server (OXIGRAPH_URL set), same engine over HTTP.

Loads are idempotent: replacing a named graph is drop + insert.
"""

from __future__ import annotations

import abc
import contextlib
from pathlib import Path

import pyoxigraph as ox
from rdflib import Graph

from kg.logging import get_logger
from kg.settings import data_dir, load_env

log = get_logger(__name__)


class GraphStore(abc.ABC):
    @abc.abstractmethod
    def replace_graph(self, graph_iri: str, turtle: str) -> tuple[int, int]:
        """Replace a named graph; returns (triples_removed, triples_added)."""

    @abc.abstractmethod
    def drop_graph(self, graph_iri: str) -> int:
        """Drop a named graph; returns triples removed."""

    @abc.abstractmethod
    def graph_size(self, graph_iri: str) -> int: ...

    @abc.abstractmethod
    def query(self, sparql: str) -> list[dict[str, str]]:
        """SELECT/ASK only; rows as {var: lexical} dicts."""

    @abc.abstractmethod
    def dump_nquads(self, path: Path) -> int:
        """Write all quads to a file; returns the quad count."""

    @abc.abstractmethod
    def named_graphs(self) -> list[str]: ...

    @abc.abstractmethod
    def rdflib_graph(self, graph_iri: str) -> Graph:
        """One named graph as an rdflib Graph."""


class EmbeddedStore(GraphStore):
    def __init__(self, path: Path | None = None, read_only: bool = False) -> None:
        self.path = path or data_dir("oxigraph")
        # Read-only mode lets the API serve a store the pipeline wrote. Opening
        # read-only while another process writes is undefined behaviour in
        # Oxigraph, so concurrent use needs the Oxigraph server (RemoteStore).
        self.store = ox.Store.read_only(str(self.path)) if read_only else ox.Store(str(self.path))

    def _graph(self, graph_iri: str) -> ox.NamedNode:
        return ox.NamedNode(graph_iri)

    def graph_size(self, graph_iri: str) -> int:
        return sum(1 for _ in self.store.quads_for_pattern(None, None, None, self._graph(graph_iri)))

    def drop_graph(self, graph_iri: str) -> int:
        removed = self.graph_size(graph_iri)
        with contextlib.suppress(Exception):
            self.store.remove_graph(self._graph(graph_iri))
        return removed

    def replace_graph(self, graph_iri: str, turtle: str) -> tuple[int, int]:
        removed = self.drop_graph(graph_iri)
        self.store.load(turtle.encode(), format=ox.RdfFormat.TURTLE, to_graph=self._graph(graph_iri))
        return removed, self.graph_size(graph_iri)

    def query(self, sparql: str) -> list[dict[str, str]]:
        from kg.ops.telemetry import span

        with span("sparql.query", engine="oxigraph-embedded", query=sparql):
            return self._query(sparql)

    def _query(self, sparql: str) -> list[dict[str, str]]:
        result = self.store.query(sparql, use_default_graph_as_union=True)
        rows: list[dict[str, str]] = []
        if isinstance(result, bool | ox.QueryBoolean):
            return [{"ask": str(bool(result)).lower()}]
        if not isinstance(result, ox.QuerySolutions):
            raise ValueError("only SELECT and ASK queries are supported here")
        for solution in result:
            row: dict[str, str] = {}
            for var in result.variables:
                term = solution[var]
                if term is not None:
                    row[var.value] = term.value
            rows.append(row)
        return rows

    def dump_nquads(self, path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = self.store.dump(format=ox.RdfFormat.N_QUADS)
        assert data is not None
        path.write_bytes(data)
        return sum(1 for _ in self.store)

    def named_graphs(self) -> list[str]:
        return [g.value for g in self.store.named_graphs()]

    def rdflib_graph(self, graph_iri: str) -> Graph:
        from rdflib import BNode, Literal, URIRef

        def convert(term: object) -> URIRef | BNode | Literal:
            if isinstance(term, ox.NamedNode):
                return URIRef(term.value)
            if isinstance(term, ox.BlankNode):
                return BNode(term.value)
            if isinstance(term, ox.Literal):
                if term.language:
                    return Literal(term.value, lang=term.language)
                datatype = term.datatype.value if term.datatype else None
                if datatype == "http://www.w3.org/2001/XMLSchema#string":
                    return Literal(term.value)
                return Literal(term.value, datatype=URIRef(datatype) if datatype else None)
            raise TypeError(f"unexpected term: {term!r}")

        g = Graph()
        for q in self.store.quads_for_pattern(None, None, None, self._graph(graph_iri)):
            g.add((convert(q.subject), convert(q.predicate), convert(q.object)))
        return g


class RemoteStore(GraphStore):
    """An Oxigraph server (compose `core` profile) over the SPARQL 1.1
    Protocol (/query, /update) and the Graph Store Protocol (/store)."""

    def __init__(self, base_url: str, timeout: float = 60.0) -> None:
        import httpx

        self.base_url = base_url.rstrip("/")
        self.http = httpx.Client(timeout=timeout)

    def query(self, sparql: str) -> list[dict[str, str]]:
        from kg.ops.telemetry import span

        with span("sparql.query", engine="oxigraph-server", query=sparql):
            return self._query(sparql)

    def _query(self, sparql: str) -> list[dict[str, str]]:
        response = self.http.post(
            f"{self.base_url}/query",
            data={"query": sparql, "union-default-graph": ""},
            headers={"Accept": "application/sparql-results+json"},
        )
        response.raise_for_status()
        payload = response.json()
        if "boolean" in payload:
            return [{"ask": str(bool(payload["boolean"])).lower()}]
        return [
            {var: binding["value"] for var, binding in row.items()} for row in payload["results"]["bindings"]
        ]

    def graph_size(self, graph_iri: str) -> int:
        rows = self.query(f"SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{graph_iri}> {{ ?s ?p ?o }} }}")
        return int(rows[0]["n"]) if rows else 0

    def drop_graph(self, graph_iri: str) -> int:
        removed = self.graph_size(graph_iri)
        if removed:
            self.http.delete(f"{self.base_url}/store", params={"graph": graph_iri}).raise_for_status()
        return removed

    def replace_graph(self, graph_iri: str, turtle: str) -> tuple[int, int]:
        removed = self.graph_size(graph_iri)
        # Graph Store Protocol PUT replaces the graph atomically.
        self.http.put(
            f"{self.base_url}/store",
            params={"graph": graph_iri},
            content=turtle.encode(),
            headers={"Content-Type": "text/turtle"},
        ).raise_for_status()
        return removed, self.graph_size(graph_iri)

    def dump_nquads(self, path: Path) -> int:
        response = self.http.get(f"{self.base_url}/store", headers={"Accept": "application/n-quads"})
        response.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
        return response.content.count(b"\n")

    def named_graphs(self) -> list[str]:
        return [r["g"] for r in self.query("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")]

    def rdflib_graph(self, graph_iri: str) -> Graph:
        response = self.http.get(
            f"{self.base_url}/store", params={"graph": graph_iri}, headers={"Accept": "application/n-triples"}
        )
        response.raise_for_status()
        g = Graph()
        if response.content.strip():
            g.parse(data=response.text, format="nt")
        return g


def open_store(path: Path | None = None, read_only: bool = False) -> EmbeddedStore:
    """The embedded store (default; one writer process at a time)."""
    return EmbeddedStore(path, read_only=read_only)


def open_query_store(path: Path | None = None) -> GraphStore:
    """Store for read-side services (API, MCP): the Oxigraph server when
    OXIGRAPH_URL is set, otherwise the embedded store opened read-only."""
    env = load_env()
    if env.oxigraph_url:
        return RemoteStore(env.oxigraph_url)
    return EmbeddedStore(path, read_only=True)
