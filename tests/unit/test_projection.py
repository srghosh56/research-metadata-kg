"""Projection extraction, query pairs and collaboration analytics (no Neo4j needed)."""

from __future__ import annotations

from pathlib import Path

import pyoxigraph as ox
import pytest
import yaml

from kg.load.guard import guard
from kg.load.store import EmbeddedStore
from kg.project.analytics import analyse, collaboration_graph
from kg.project.projection import REL_SPECS, extract

ROOT = Path(__file__).parents[2]


@pytest.fixture()
def store(tmp_path: Path) -> EmbeddedStore:
    s = EmbeddedStore(tmp_path / "ox")
    s.store.load((ROOT / "tests" / "fixtures" / "sample_graph.trig").read_bytes(), format=ox.RdfFormat.TRIG)
    return s


def test_extract_nodes_and_relationships(store: EmbeddedStore) -> None:
    proj = extract(store)
    counts = proj.counts()
    assert counts["node:Output"] == 9 and counts["node:Person"] == 3 and counts["node:Organization"] == 2
    assert {r for r, *_ in REL_SPECS} == set(proj.rels)
    assert counts["rel:DEPENDS_ON"] == 2 and counts["rel:CREATED"] == 5
    assert any(r["link"] == "supplementTo" for r in proj.rels["RELATED_TO"])
    kinds = {n["iri"].rsplit("/", 1)[-1]: n["kind"] for n in proj.nodes["Output"]}
    assert kinds["numpy"] == "Software"


def test_pairs_file_has_twelve_queries_and_sparql_twins_parse() -> None:
    pairs = yaml.safe_load((ROOT / "queries" / "cypher" / "pairs.yaml").read_text())
    assert len(pairs) == 12
    for pair in pairs:
        assert pair["cypher"].strip()
        if "sparql" in pair:
            guard(pair["sparql"], limit=100_000)


def test_collaboration_analytics(store: EmbeddedStore) -> None:
    g = collaboration_graph(store)
    assert g.number_of_nodes() == 3 and g.number_of_edges() == 1  # Garcia and Chen co-created ds1
    report = analyse(g)
    assert report["components"] == 2 and report["communities"] >= 1
    assert report["top_degree"][0]["degree"] == 1


@pytest.mark.docker
def test_cypher_matches_sparql_on_neo4j() -> None:  # pragma: no cover - needs a Neo4j server
    from testcontainers.neo4j import Neo4jContainer

    from kg.project.cli import normalise
    from kg.project.projection import load_neo4j, run_cypher

    with Neo4jContainer("neo4j:5.26.4-community") as neo:
        url, password = neo.get_connection_url(), neo.password
        s = EmbeddedStore(Path("/tmp") / "rmkg-neo4j-test")
        s.store.load(
            (ROOT / "tests" / "fixtures" / "sample_graph.trig").read_bytes(), format=ox.RdfFormat.TRIG
        )
        load_neo4j(extract(s), url, "neo4j", password)
        for pair in yaml.safe_load((ROOT / "queries" / "cypher" / "pairs.yaml").read_text()):
            if "sparql" in pair:
                cy = run_cypher(url, "neo4j", password, pair["cypher"])
                sp = s.query(guard(pair["sparql"], limit=100_000).sparql)
                assert normalise(cy) == normalise(sp), pair["id"]
