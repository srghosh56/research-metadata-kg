"""GraphRAG retrieval, answering and evaluation helpers (offline)."""

from __future__ import annotations

from pathlib import Path

import pyoxigraph as ox
import pytest

from kg.agent.llm import MockLLM
from kg.agent.tools import EntityIndex
from kg.graphrag.evaluate import name_recall
from kg.graphrag.judge import calibrate_from_labels
from kg.graphrag.retrieve import graph_context, vector_context
from kg.graphrag.systems import Systems
from kg.index.documents import build_documents
from kg.index.search import HashEmbedder, LocalIndex
from kg.load.store import EmbeddedStore

ID = "https://w3id.org/rmkg/id/"


@pytest.fixture()
def setup(tmp_path: Path) -> tuple[EmbeddedStore, LocalIndex]:
    store = EmbeddedStore(tmp_path / "ox")
    store.store.load(
        (Path(__file__).parents[1] / "fixtures" / "sample_graph.trig").read_bytes(), format=ox.RdfFormat.TRIG
    )
    index = LocalIndex(embedder=HashEmbedder(), directory=tmp_path / "idx")
    index.upsert(build_documents(store))
    return store, index


def test_graph_context_links_entities_and_expands(setup) -> None:  # type: ignore[no-untyped-def]
    store, index = setup
    ctx = graph_context(store, index, EntityIndex(store), "Who works with Maria Garcia?", hops=2)
    assert ID + "person/orcid/0000-0002-1825-0097" in ctx.seeds
    assert ID + "org/ror/04rrcya72" in ctx.iris()
    assert any(p == "creator" for _, p, _ in ctx.triples)
    assert "Graph facts" in ctx.render()


def test_fanout_pruning_bounds_context(setup) -> None:  # type: ignore[no-untyped-def]
    store, index = setup
    small = graph_context(store, index, EntityIndex(store), "Maria Garcia", hops=2, fanout=1)
    big = graph_context(store, index, EntityIndex(store), "Maria Garcia", hops=2, fanout=40)
    assert len(small.iris()) < len(big.iris())


def test_systems_cite_and_vector_context(setup) -> None:  # type: ignore[no-untyped-def]
    store, index = setup
    reply = f"Marine Institute [{ID}org/ror/04rrcya72]."
    systems = Systems(store, index, MockLLM(lambda m: reply))
    for name in ("vector", "graph", "hybrid"):
        ans = systems.answer(name, "Which organisation is Maria Garcia affiliated with?")
        assert ans.citations == [ID + "org/ror/04rrcya72"]
    assert vector_context(index, "ocean temperature").passages


def test_name_recall_and_calibration(tmp_path: Path) -> None:
    assert name_recall("Marine Institute and Coastal University", ["Marine Institute", "Other"], 2) == 0.5
    assert name_recall("nothing", ["A"], 1) == 0.0
    csv_path = tmp_path / "j.csv"
    csv_path.write_text(
        "id,system,kind,question,answer,judge_verdict,my_label\n"
        "a,graph,f,q,x,1,1\nb,graph,f,q,x,0,0\nc,graph,f,q,x,1,0\nd,graph,f,q,x,0,0\n"
    )
    result = calibrate_from_labels(csv_path)
    assert result is not None and result["labelled"] == 4 and result["agreement"] == 0.75


def test_llm_failures_are_absorbed(setup) -> None:  # type: ignore[no-untyped-def]
    from kg.agent.llm import UsageMeter
    from kg.graphrag.judge import judge_faithful

    store, index = setup

    def broken(messages: list[dict[str, str]]) -> str:
        raise RuntimeError("500 prediction aborted, token repeat limit reached")

    systems = Systems(store, index, MockLLM(broken))
    ans = systems.answer("graph", "Which organisation is Maria Garcia affiliated with?")
    assert ans.text == "" and systems.meter.errors == 1
    meter = UsageMeter()
    assert judge_faithful(MockLLM(broken), "q", "a", "ctx", meter) is False and meter.errors == 1


def test_quoted_title_outranks_generic_labels() -> None:
    """A quoted title must win seed selection over short generic labels that
    happen to occur in the question wording (seen in the real eval: the
    subject "organisation" displaced the quoted title)."""
    index = EntityIndex.__new__(EntityIndex)
    index.entries = [
        ("https://w3id.org/rmkg/id/subject/a", "organisation", "subject"),
        ("https://w3id.org/rmkg/id/subject/b", "measurements", "subject"),
        ("https://w3id.org/rmkg/id/subject/c", "microscope system", "subject"),
        ("https://w3id.org/rmkg/id/output/t", "Multi-resolution microscope system for plants", "output"),
    ]
    index.labels = [label.lower() for _, label, _ in index.entries]
    question = (
        'Which organisations do the creators of "Multi-resolution microscope system for plants" '
        "belong to? Include measurements."
    )
    first = index.mentions(question, limit=1, quoted_first=True)
    assert [h.kind for h in first] == ["output"]


def test_prune_shares_fanout_across_edge_types() -> None:
    """Many equally-connected references must not crowd out the creators."""
    from collections import Counter

    from kg.graphrag.retrieve import _PREDICATE_RANK, _prune

    candidates: Counter[str] = Counter({f"ref{i:03d}": 1 for i in range(100)})
    rank = dict.fromkeys(candidates, _PREDICATE_RANK["references"])
    for name in ("zz-creator-1", "zz-creator-2"):
        candidates[name] = 1
        rank[name] = _PREDICATE_RANK["creator"]
    kept = _prune(candidates, rank, fanout=10)
    assert len(kept) == 10
    assert {"zz-creator-1", "zz-creator-2"} <= set(kept)


def test_identified_person_outranks_same_name_mentions() -> None:
    """Unresolved per-record mentions share a name; the ORCID node must win."""
    index = EntityIndex.__new__(EntityIndex)
    local = "https://w3id.org/rmkg/id/person/local/"
    index.entries = [(f"{local}{i}", "Ada Example", "person") for i in range(60)]
    index.entries.append(("https://w3id.org/rmkg/id/person/orcid/0000-0001", "Ada Example", "person"))
    index.labels = [label.lower() for _, label, _ in index.entries]
    index.identified = {"ada example": [60]}
    question = "Which organisations is Ada Example affiliated with?"
    plain = index.mentions(question, limit=1)
    assert "/orcid/" not in plain[0].iri
    best = index.mentions(question, limit=1, prefer_identified=True)
    assert "/orcid/" in best[0].iri


def test_hybrid_render_keeps_vector_passages() -> None:
    """A large graph context must not push every vector passage out of the prompt."""
    from kg.graphrag.retrieve import Context

    graph = Context(passages={f"g{i}": "graph record" for i in range(30)})
    vector = Context(passages={"v1": "vector record one", "v2": "vector record two"})
    rendered = vector.merge(graph).render(max_passages=12)
    assert "[v1]" in rendered and "[v2]" in rendered
