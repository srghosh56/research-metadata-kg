"""Impact analysis on the hand-built fixture graph with known answers."""

from __future__ import annotations

from pathlib import Path

import pyoxigraph as ox
import pytest

from kg.impact.analysis import changes_since, impact
from kg.load.store import EmbeddedStore
from kg.logging import new_run_id
from kg.ops import db

ID = "https://w3id.org/rmkg/id/"
DS = ID + "output/doi/10.5281%2Fzenodo.1001"
SW = ID + "output/doi/10.5281%2Fzenodo.1002"
NUMPY = ID + "output/local/numpy"
CBLAS = ID + "output/local/cblas"


@pytest.fixture()
def store(tmp_path: Path) -> EmbeddedStore:
    s = EmbeddedStore(tmp_path / "ox")
    trig = (Path(__file__).parents[1] / "fixtures" / "sample_graph.trig").read_bytes()
    s.store.load(trig, format=ox.RdfFormat.TRIG)
    return s


def _by_iri(result: dict) -> dict:  # type: ignore[type-arg]
    return {a["iri"]: a for a in result["affected"]}


def test_dependency_chain_with_paths(store: EmbeddedStore) -> None:
    result = impact(CBLAS, second_ring=False, store=store)
    found = _by_iri(result)
    assert found[NUMPY]["distance"] == 1
    assert found[NUMPY]["link_types"] == ["dependsOn"]
    assert found[SW]["distance"] == 2
    assert [s["to"] for s in found[SW]["path"]] == [NUMPY, SW]
    # ranking: closer first
    order = [a["iri"] for a in result["affected"]]
    assert order.index(NUMPY) < order.index(SW)


def test_dataset_impact_covers_derivation_citation_supplement_partof(store: EmbeddedStore) -> None:
    found = _by_iri(impact(DS, max_depth=1, second_ring=False, store=store))
    expected = {
        ID + "output/doi/10.5281%2Fzenodo.3001": "derivedFrom",
        ID + "output/doi/10.5281%2Fzenodo.2001": "references",
        SW: "supplementTo",
        ID + "output/local/coll1": "isPartOf",
    }
    for iri, link in expected.items():
        assert iri in found, iri
        assert found[iri]["link_types"] == [link]


def test_version_chain(store: EmbeddedStore) -> None:
    v1 = ID + "output/doi/10.5281%2Fzenodo.0801"
    found = _by_iri(impact(v1, second_ring=False, store=store))
    assert found[ID + "output/doi/10.5281%2Fzenodo.0902"]["distance"] == 1
    assert found[SW]["distance"] == 2
    assert found[SW]["link_types"] == ["newVersionOf", "newVersionOf"]


def test_subject_concept_impact(store: EmbeddedStore) -> None:
    found = _by_iri(impact(ID + "subject/oceanography", max_depth=2, second_ring=False, store=store))
    assert DS in found and found[DS]["link_types"] == ["about"]
    assert found[ID + "subject/climatology"]["link_types"] == ["narrower"]


def test_organisation_and_second_ring(store: EmbeddedStore) -> None:
    found = _by_iri(impact(ID + "org/ror/02abcde99", max_depth=1, store=store))
    # outputs of people affiliated with Coastal University
    assert found[SW]["link_types"] == ["affiliatedCreatorOf"]
    assert found[ID + "output/doi/10.5281%2Fzenodo.3001"]["ring"] == 1


def test_second_ring_shared_creator(store: EmbeddedStore) -> None:
    found = _by_iri(impact(ID + "output/doi/10.5281%2Fzenodo.2001", max_depth=1, store=store))
    # 2001 is created by Garcia, who also created DS -> shared creator
    assert found[DS]["ring"] == 2
    assert found[DS]["path"][-1]["via"] == ID + "person/orcid/0000-0002-1825-0097"


def test_labels_and_limits(store: EmbeddedStore) -> None:
    result = impact(CBLAS, max_results=1, second_ring=False, store=store)
    assert result["count"] == 1
    assert result["start"]["label"] == "cblas"
    assert result["affected"][0]["label"] == "numpy"


def test_changes_since_run() -> None:
    new_run_id()
    db.init_db()
    with db.session_scope() as session:
        session.add(db.GraphDiff(run_id="r1", source="s", graph_iri="g", entity_iri=DS, added=10, removed=0))
    import time

    time.sleep(0.01)
    with db.session_scope() as session:
        session.add(db.GraphDiff(run_id="r2", source="s", graph_iri="g", entity_iri=DS, added=2, removed=1))
    assert [c["run_id"] for c in changes_since(DS)] == ["r1", "r2"]
    assert [c["run_id"] for c in changes_since(DS, "r1")] == ["r2"]
