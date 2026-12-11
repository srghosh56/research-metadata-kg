"""Hybrid search: BM25, dense (hash embedder), RRF, facets, persistence, incremental build."""

from __future__ import annotations

from pathlib import Path

import pyoxigraph as ox
import pytest

from kg.index.build import build_index
from kg.index.documents import SearchDoc, build_documents
from kg.index.search import HashEmbedder, LocalIndex, rrf, tokenize
from kg.load.store import EmbeddedStore
from kg.logging import new_run_id
from kg.ops import db

ID = "https://w3id.org/rmkg/id/"


def _docs() -> list[SearchDoc]:
    return [
        SearchDoc(
            iri="urn:1",
            type="Dataset",
            title="Ocean temperature dataset",
            subjects=["oceanography"],
            year=2024,
        ),
        SearchDoc(
            iri="urn:2", type="Software", title="wavetool spectral analysis", subjects=["signal processing"]
        ),
        SearchDoc(
            iri="urn:3",
            type="Dataset",
            title="Sea surface temperature climatology",
            year=2025,
            licence="https://spdx.org/licenses/CC0-1.0",
        ),
    ]


def test_tokenize_drops_stopwords_and_case() -> None:
    assert tokenize("The Ocean, and THE sea!") == ["ocean", "sea"]


def test_rrf_rewards_agreement() -> None:
    fused = rrf({"a": ["x", "y", "z"], "b": ["y", "x"]})
    assert [f[0] for f in fused][:2] == ["x", "y"] or [f[0] for f in fused][:2] == ["y", "x"]
    assert fused[-1][0] == "z"


def test_bm25_dense_hybrid_and_filters(tmp_path: Path) -> None:
    index = LocalIndex(embedder=HashEmbedder(), directory=tmp_path)
    index.upsert(_docs())
    assert index.search("ocean temperature", mode="bm25")[0].iri == "urn:1"
    assert index.search("temperature", mode="dense", limit=2)
    hybrid = index.search("temperature", mode="hybrid", filters={"year": 2025})
    assert [h.iri for h in hybrid] == ["urn:3"]
    facets = index.facets(None)
    assert dict(facets["type"]) == {"Dataset": 2, "Software": 1}


def test_persistence_and_removal(tmp_path: Path) -> None:
    index = LocalIndex(embedder=HashEmbedder(), directory=tmp_path)
    index.upsert(_docs())
    index.save()
    loaded = LocalIndex.load(embedder=HashEmbedder(), directory=tmp_path)
    assert len(loaded.docs) == 3 and len(loaded.vectors) == 3
    assert loaded.remove("urn:2") and not loaded.search("wavetool", mode="bm25")


def test_documents_and_incremental_build(tmp_path: Path) -> None:
    new_run_id()
    store = EmbeddedStore(tmp_path / "ox")
    store.store.load(
        (Path(__file__).parents[1] / "fixtures" / "sample_graph.trig").read_bytes(), format=ox.RdfFormat.TRIG
    )
    docs = {d.iri: d for d in build_documents(store)}
    ds = docs[ID + "output/doi/10.5281%2Fzenodo.1001"]
    assert ds.type == "Dataset" and "Maria Garcia" in ds.creators and ds.subjects == ["Oceanography"]

    first = build_index(store, HashEmbedder(), full=True)
    assert first["mode"] == "full" and first["documents"] == len(docs)
    # a change recorded in the run diffs is picked up incrementally
    db.init_db()
    with db.session_scope() as session:
        session.add(
            db.GraphDiff(run_id="r2", source="s", graph_iri="g", entity_iri=ds.iri, added=1, removed=0)
        )
    second = build_index(store, HashEmbedder())
    assert second["mode"] == "incremental" and second["upserted"] == 1
    assert second["total_documents"] == first["documents"]


def test_search_evaluation_metrics(tmp_path: Path) -> None:
    from kg.index.evaluate import _metrics, evaluate, make_queries

    m = _metrics(["a", "b", "c"], {"b"})
    assert m["recall@1"] == 0 and m["recall@5"] == 1 and m["mrr"] == 0.5
    index = LocalIndex(embedder=HashEmbedder(), directory=tmp_path)
    docs = [
        SearchDoc(
            iri=f"urn:{i}",
            type="Dataset",
            title=f"study number {i} of coastal ocean heat budget",
            subjects=["ocean" if i % 2 else "climate"],
        )
        for i in range(12)
    ]
    index.upsert(docs)
    queries = make_queries(index, n_known=3, n_subject=2)
    assert len(queries) == 5
    report = evaluate(index, queries)
    assert set(report["modes"]) == {"bm25", "dense", "hybrid"}
    assert 0 <= report["modes"]["hybrid"]["all"]["ndcg@10"] <= 1


def test_mock_embedder_selected_by_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from kg.index.search import get_embedder

    monkeypatch.setenv("KG_EMBEDDINGS_MOCK", "1")
    assert isinstance(get_embedder(), HashEmbedder)
