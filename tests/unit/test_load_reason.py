"""Store, loader, provenance, diff and reasoning tests (embedded store)."""

from __future__ import annotations

from pathlib import Path

from kg.load.run import PROV_GRAPH, dump, run_load, write_run_diff
from kg.load.store import EmbeddedStore
from kg.logging import current_run_id, new_run_id
from kg.ontology import ns
from kg.ops import db
from kg.reason.owl_rl import compare_competency_questions, materialise
from kg.settings import data_dir

TTL_A = """# source=test record=rec-1 entity=https://w3id.org/rmkg/id/output/doi/10.1%2Fa
@prefix rmkg: <https://w3id.org/rmkg/ontology#> .
<https://w3id.org/rmkg/id/output/doi/10.1%2Fa> a rmkg:Dataset ;
    rmkg:title "A"@en ;
    rmkg:creator <https://w3id.org/rmkg/id/person/orcid/0000-0002-1825-0097> ;
    rmkg:isPartOf <https://w3id.org/rmkg/id/output/doi/10.1%2Fcoll> .
<https://w3id.org/rmkg/id/output/doi/10.1%2Fcoll> a rmkg:Dataset ;
    rmkg:isPartOf <https://w3id.org/rmkg/id/output/doi/10.1%2Fsuper> .
<https://w3id.org/rmkg/id/person/orcid/0000-0002-1825-0097> a rmkg:Person ; rmkg:name "Maria Garcia" .
"""


def _store(tmp_path: Path) -> EmbeddedStore:
    return EmbeddedStore(tmp_path / "ox")


def _write_mapped(content: str, name: str = "rec1.ttl") -> Path:
    out = data_dir("mapped", "test")
    path = out / name
    path.write_text(content, encoding="utf-8")
    return path


def test_replace_graph_is_idempotent(tmp_path: Path) -> None:
    store = _store(tmp_path)
    removed, added = store.replace_graph("urn:g1", "<urn:s> <urn:p> <urn:o> .")
    assert (removed, added) == (0, 1)
    removed, added = store.replace_graph("urn:g1", "<urn:s> <urn:p> <urn:o> .")
    assert (removed, added) == (1, 1)
    assert store.graph_size("urn:g1") == 1


def test_query_union_and_ask(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.replace_graph("urn:g1", "<urn:s> <urn:p> <urn:o> .")
    rows = store.query("SELECT ?s WHERE { ?s ?p ?o }")
    assert rows == [{"s": "urn:s"}]
    assert store.query("ASK { <urn:s> ?p ?o }") == [{"ask": "true"}]


def test_load_run_provenance_diff_and_delete(tmp_path: Path) -> None:
    new_run_id()
    store = _store(tmp_path)
    _write_mapped(TTL_A)
    db.init_db()
    # register a deleted record whose graph exists from a previous load
    stale_graph = ns.graph_iri("test", "rec-gone")
    store.replace_graph(stale_graph, "<urn:x> <urn:p> <urn:o> .")
    with db.session_scope() as session:
        session.add(db.RecordState(source="test", record_id="rec-gone", content_hash="h", status="deleted"))

    counts = run_load(store)
    assert counts["graphs_loaded"] >= 1
    assert counts["graphs_removed"] == 1
    graph_iri = ns.graph_iri("test", "rec-1")
    assert store.graph_size(graph_iri) > 0
    assert store.graph_size(stale_graph) == 0

    # provenance in the prov graph
    rows = store.query(
        f"SELECT ?run WHERE {{ GRAPH <{PROV_GRAPH}> {{ <{graph_iri}> "
        "<http://www.w3.org/ns/prov#wasGeneratedBy> ?run } }"
    )
    assert rows and "/run/" in rows[0]["run"]

    # second load: unchanged
    counts2 = run_load(store)
    assert counts2["graphs_loaded"] == 0
    assert counts2["graphs_unchanged"] >= 1

    diff_path = write_run_diff(current_run_id())
    assert diff_path.exists()


def test_dump_writes_nquads(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.replace_graph("urn:g1", "<urn:s> <urn:p> <urn:o> .")
    path = dump(store)
    assert path.exists()
    assert "<urn:s> <urn:p> <urn:o> <urn:g1>" in path.read_text()


def test_reasoning_materialises_transitive_and_inverse(tmp_path: Path) -> None:
    new_run_id()
    store = _store(tmp_path)
    _write_mapped(TTL_A)
    run_load(store)
    stats = materialise(store)
    assert stats["inferred"] > 0

    # transitive isPartOf: a -> super via coll
    rows = store.query(
        """
        PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
        SELECT ?super WHERE {
          <https://w3id.org/rmkg/id/output/doi/10.1%2Fa> rmkg:isPartOf ?super .
        }"""
    )
    supers = {r["super"] for r in rows}
    assert "https://w3id.org/rmkg/id/output/doi/10.1%2Fsuper" in supers

    # inverse hasPart materialised
    rows = store.query(
        """
        PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
        SELECT ?part WHERE {
          <https://w3id.org/rmkg/id/output/doi/10.1%2Fcoll> rmkg:hasPart ?part .
        }"""
    )
    assert rows, "inverse property not materialised"

    # re-run is idempotent (inferred graph replaced, same size)
    stats2 = materialise(store)
    assert stats2["inferred"] == stats["inferred"]


def test_compare_cq_reports_changes(tmp_path: Path) -> None:
    new_run_id()
    store = _store(tmp_path)
    _write_mapped(TTL_A)
    run_load(store)
    materialise(store)
    report = compare_competency_questions(store)
    assert len(report) == 20
    by_name = {r["cq"]: r for r in report}
    # collection membership rollup gains rows under inference
    assert (
        by_name["cq10_collection_members"]["with_inference"]
        >= by_name["cq10_collection_members"]["without_inference"]
    )


def test_changed_record_replaces_mapping_and_deleted_is_not_reloaded(tmp_path: Path) -> None:
    from kg.map.cli import map_one, mapped_path
    from kg.map.engine import load_crosswalks

    new_run_id()
    cw = load_crosswalks()
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    v1 = raw_dir / "aaa.json"
    v1.write_text('{"id": "10.1/z", "attributes": {"doi": "10.1/z", "titles": [{"title": "Old"}]}}')
    v2 = raw_dir / "bbb.json"
    v2.write_text('{"id": "10.1/z", "attributes": {"doi": "10.1/z", "titles": [{"title": "New"}]}}')
    p1 = map_one("datacite", "doi:10.1/z", v1, cw)
    p2 = map_one("datacite", "doi:10.1/z", v2, cw)
    assert p1 == p2 == mapped_path("datacite", "doi:10.1/z")
    assert "New" in p2.read_text() and "Old" not in p2.read_text()  # type: ignore[union-attr]
    # unchanged raw: file untouched (cheap skip)
    mtime = p2.stat().st_mtime_ns  # type: ignore[union-attr]
    map_one("datacite", "doi:10.1/z", v2, cw)
    assert p2.stat().st_mtime_ns == mtime  # type: ignore[union-attr]

    store = _store(tmp_path)
    db.init_db()
    with db.session_scope() as session:
        session.add(
            db.RecordState(source="datacite", record_id="doi:10.1/z", content_hash="h", status="deleted")
        )
    run_load(store)
    assert store.graph_size(ns.graph_iri("datacite", "doi:10.1/z")) == 0


def test_replica_comparison_against_mock_endpoint(tmp_path: Path) -> None:
    import httpx
    import respx

    from kg.load.replica import compare

    store = _store(tmp_path)
    store.store.load(
        (Path(__file__).parents[1] / "fixtures" / "sample_graph.trig").read_bytes(),
        format=__import__("pyoxigraph").RdfFormat.TRIG,
    )

    def replica(request: httpx.Request) -> httpx.Response:
        # the "replica" answers from the same data, so every query must match
        from urllib.parse import parse_qs

        query = parse_qs(request.content.decode())["query"][0]
        rows = store.query(query)
        if rows and "ask" in rows[0] and len(rows[0]) == 1:
            return httpx.Response(200, json={"boolean": rows[0]["ask"] == "true"})
        variables = sorted({k for r in rows for k in r})
        bindings = [{k: {"type": "literal", "value": v} for k, v in r.items()} for r in rows]
        return httpx.Response(200, json={"head": {"vars": variables}, "results": {"bindings": bindings}})

    with respx.mock:
        respx.post("http://replica.test/sparql").mock(side_effect=replica)
        report = compare(store, "http://replica.test/sparql", repeats=1)
    assert report["equal"] == len(report["queries"]) == 25
