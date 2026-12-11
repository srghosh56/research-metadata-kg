"""API tests against the fixture graph (in-process, no services)."""

from __future__ import annotations

import json
from pathlib import Path

import pyoxigraph as ox
import pytest
from fastapi.testclient import TestClient
from rdflib import Graph

from kg.api.app import create_app, resolve_iri
from kg.api.security import hash_key
from kg.load.store import EmbeddedStore
from kg.ops import db

ID = "https://w3id.org/rmkg/id/"


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    store = EmbeddedStore(tmp_path / "ox")
    store.store.load(
        (Path(__file__).parents[1] / "fixtures" / "sample_graph.trig").read_bytes(), format=ox.RdfFormat.TRIG
    )
    monkeypatch.setenv("API_KEY_HASHES", hash_key("s3cret"))
    from kg import settings

    settings.load_env.cache_clear()
    return TestClient(create_app(store=store))


def test_resolve_iri_reencodes_doi() -> None:
    assert resolve_iri("output/doi/10.5281/zenodo.1001") == ID + "output/doi/10.5281%2Fzenodo.1001"
    assert resolve_iri("https://example.org/x") == "https://example.org/x"


def test_health_ready_metrics(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").json()["status"] == "ready"
    client.get("/health")
    body = client.get("/metrics").text
    assert "rmkg_api_requests_total" in body


def test_entity_with_neighbourhood_and_provenance(client: TestClient) -> None:
    r = client.get("/entities/output/doi/10.5281/zenodo.1001")
    assert r.status_code == 200
    data = r.json()
    assert data["label"] == "Ocean temperature dataset 2023"
    assert any(row["p"].endswith("#creator") for row in data["outgoing"])
    assert any(row["s"].endswith("zenodo.3001") for row in data["incoming"])
    assert data["provenance"] and data["provenance"][0]["g"].endswith("/graph/test/ds1")
    assert client.get("/entities/output/local/nope").status_code == 404


def test_search(client: TestClient) -> None:
    results = client.get("/search", params={"q": "wavetool"}).json()["results"]
    assert results and results[0]["kind"] == "output"
    people = client.get("/search", params={"q": "Garcia", "kind": "person"}).json()["results"]
    assert people and all(p["kind"] == "person" for p in people)


def test_sparql_guarded(client: TestClient) -> None:
    ok = client.post("/sparql", json={"query": "SELECT ?d WHERE { ?d a rmkg:Dataset }"})
    assert ok.status_code == 200 and ok.json()["count"] >= 2 and "LIMIT" in ok.json()["query"]
    get = client.get("/sparql", params={"query": "ASK { ?s ?p ?o }"})
    assert get.json()["rows"] == [{"ask": "true"}]
    bad = client.post("/sparql", json={"query": "DELETE WHERE { ?s ?p ?o }"})
    assert bad.status_code == 400
    raw = client.post(
        "/sparql", content="SELECT * WHERE { ?s ?p ?o }", headers={"content-type": "application/sparql-query"}
    )
    assert raw.status_code == 200


def test_sparql_rate_limit(client: TestClient) -> None:
    codes = [client.get("/sparql", params={"query": "ASK { ?s ?p ?o }"}).status_code for _ in range(25)]
    assert 429 in codes


def test_impact_endpoint(client: TestClient) -> None:
    data = client.get("/impact/output/local/cblas", params={"depth": 2, "second_ring": False}).json()
    assert data["count"] == 2 and data["affected"][0]["path"]


def test_catalog_jsonld_and_turtle(client: TestClient) -> None:
    r = client.get("/catalog")
    assert r.headers["content-type"].startswith("application/ld+json")
    g = Graph().parse(data=r.text, format="json-ld")
    datasets = list(g.subjects(None, None))
    assert datasets
    t = client.get("/catalog", params={"format": "turtle"})
    g2 = Graph().parse(data=t.text, format="turtle")
    from rdflib.namespace import DCAT, RDF

    assert len(list(g2.subjects(RDF.type, DCAT.Dataset))) == 3
    assert (None, DCAT.landingPage, None) in g2


def test_curation_requires_key_and_accepts(client: TestClient) -> None:
    db.init_db()
    with db.session_scope() as session:
        session.add(
            db.CurationSuggestion(
                kind="licence",
                origin="agent",
                subject_iri=ID + "output/local/numpy",
                payload={"license_iri": "https://spdx.org/licenses/BSD-3-Clause"},
            )
        )
    pending = client.get("/curation").json()["suggestions"]
    sid = pending[0]["id"]
    assert client.post(f"/curation/{sid}/accept", json={}).status_code == 401
    assert client.post(f"/curation/{sid}/accept", json={}, headers={"X-API-Key": "wrong"}).status_code == 403
    ok = client.post(f"/curation/{sid}/accept", json={"reason": "checked"}, headers={"X-API-Key": "s3cret"})
    assert ok.status_code == 200 and ok.json()["status"] == "accepted"
    assert client.get("/curation", params={"status": "accepted"}).json()["suggestions"][0]["id"] == sid


def test_runs_and_quality(client: TestClient) -> None:
    db.init_db()
    with db.session_scope() as session:
        session.add(
            db.RunStat(run_id="r1", source="s", stage="harvest", started_at=db.utcnow(), counts={"new": 1})
        )
        session.add(db.QualityScore(run_id="r1", source="s", record_id="x", score=0.7, detail={}))
    assert client.get("/runs").json()["runs"][0]["counts"] == {"new": 1}
    q = client.get("/quality").json()
    assert q["per_source"][0]["avg_score"] == 0.7


def test_ask_with_mock_llm(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from kg.agent import graph as agent_graph
    from kg.agent.llm import MockLLM

    def responder(messages: list[dict[str, str]]) -> str:
        last = messages[-1]["content"]
        if "Classify the request" in last:
            return json.dumps({"intent": "sparql"})
        if "Return JSON with keys" in last:
            return json.dumps({"sparql": "SELECT ?d WHERE { ?d a rmkg:Dataset }"})
        return "There are datasets."

    monkeypatch.setattr(agent_graph, "get_llm", lambda mock=None: MockLLM(responder))
    r = client.post("/ask", json={"question": "Which datasets exist?"})
    assert r.status_code == 200
    body = r.json()
    assert body["intent"] == "sparql" and body["rows"]
    assert client.post("/ask", json={"question": "x"}).status_code == 422


def test_hybrid_search_with_facets_examples_and_anomalies(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kg.index import search as search_mod
    from kg.index.documents import SearchDoc
    from kg.index.search import HashEmbedder, LocalIndex

    index = LocalIndex(embedder=HashEmbedder())
    index.upsert(
        [
            SearchDoc(iri="urn:1", type="Dataset", title="Ocean temperature", year=2024),
            SearchDoc(iri="urn:2", type="Software", title="Ocean model code", year=2023),
        ]
    )
    index.save()
    monkeypatch.setattr(search_mod, "get_embedder", lambda mock=None: HashEmbedder())
    body = client.get("/search", params={"q": "ocean", "type": "Dataset"}).json()
    assert body["mode"] == "hybrid" and [r["iri"] for r in body["results"]] == ["urn:1"]
    assert dict(body["facets"]["type"]) == {"Dataset": 1}
    assert client.get("/search", params={"q": "Garcia", "mode": "label"}).json()["mode"] == "label"

    examples = client.get("/examples").json()["examples"]
    assert len(examples) == 45 and {e["group"] for e in examples} == {"cq", "examples"}
    assert client.get("/anomalies").json() == {"alerts": [], "evaluation": None}
