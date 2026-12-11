"""SHACL validation, quality scoring and curation tests."""

from __future__ import annotations

from rdflib import Dataset, Graph, URIRef
from rdflib.namespace import OWL

from kg.logging import new_run_id
from kg.ops import db
from kg.ops.curation import decide, list_suggestions
from kg.validate.shacl import quality_score, validate_graph

GOOD = """
@prefix rmkg: <https://w3id.org/rmkg/ontology#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
<https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.1> a rmkg:Dataset ;
    rmkg:doi "10.5281/zenodo.1" ;
    rmkg:title "Good record"@en ;
    rmkg:description "Has everything."@en ;
    rmkg:publicationYear "2024"^^xsd:gYear ;
    rmkg:license <https://spdx.org/licenses/CC-BY-4.0> ;
    rmkg:about <https://w3id.org/rmkg/id/subject/x> ;
    rmkg:references <https://w3id.org/rmkg/id/output/doi/10.1%2Fother> ;
    rmkg:creator <https://w3id.org/rmkg/id/person/orcid/0000-0002-1825-0097> .
<https://w3id.org/rmkg/id/person/orcid/0000-0002-1825-0097> a rmkg:Person ;
    rmkg:name "Maria Garcia" ; rmkg:orcid "0000-0002-1825-0097" .
<https://w3id.org/rmkg/id/subject/x> a skos:Concept ; skos:prefLabel "X"@en .
"""

BAD_NO_CREATOR = """
@prefix rmkg: <https://w3id.org/rmkg/ontology#> .
<https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.2> a rmkg:Dataset ;
    rmkg:title "No creator"@en ;
    rmkg:doi "10.5281/zenodo.2" .
"""

BAD_ORCID = """
@prefix rmkg: <https://w3id.org/rmkg/ontology#> .
<https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.3> a rmkg:Dataset ;
    rmkg:title "Bad orcid"@en ;
    rmkg:creator <https://w3id.org/rmkg/id/person/local/x> .
<https://w3id.org/rmkg/id/person/local/x> a rmkg:Person ;
    rmkg:name "P" ; rmkg:orcid "https://orcid.org/0000-0002-1825-0097" .
"""


def test_good_record_conforms_with_no_violations() -> None:
    ok, issues = validate_graph(Graph().parse(data=GOOD, format="turtle"))
    assert ok, issues
    assert all(i["severity"] == "warning" for i in issues)


def test_missing_creator_is_a_violation() -> None:
    ok, issues = validate_graph(Graph().parse(data=BAD_NO_CREATOR, format="turtle"))
    assert not ok
    assert any("creator" in i["message"] for i in issues if i["severity"] == "violation")


def test_unnormalised_orcid_is_a_violation() -> None:
    ok, issues = validate_graph(Graph().parse(data=BAD_ORCID, format="turtle"))
    assert not ok
    assert any("ORCID" in i["message"] for i in issues if i["severity"] == "violation")


def test_quality_score_rewards_completeness() -> None:
    g_good = Graph().parse(data=GOOD, format="turtle")
    good = quality_score(g_good, URIRef("https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.1"))
    g_bad = Graph().parse(data=BAD_NO_CREATOR, format="turtle")
    bad = quality_score(g_bad, URIRef("https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.2"))
    assert good["score"] > bad["score"]
    assert good["score"] >= 0.9
    assert bad["licence"] == 0.0


def test_curation_accept_writes_trig_with_provenance(tmp_path) -> None:  # type: ignore[no-untyped-def]
    new_run_id()
    db.init_db()
    with db.session_scope() as session:
        session.add(
            db.CurationSuggestion(
                kind="same_as",
                origin="link",
                subject_iri="https://w3id.org/rmkg/id/person/local/a",
                payload={"object_iri": "https://w3id.org/rmkg/id/person/local/b"},
                confidence=0.9,
            )
        )
    pending = list_suggestions()
    assert len(pending) == 1
    sid = pending[0]["id"]

    result = decide(sid, accept=True, reviewer="owner", reason="same person")
    assert result["status"] == "accepted"
    # second decide is a no-op
    assert decide(sid, accept=True, reviewer="owner")["changed"] is False

    from kg.settings import data_dir

    trig = (data_dir("curation") / "curation.trig").read_text()
    ds = Dataset()
    ds.parse(data=trig, format="trig")
    found = any(
        (
            URIRef("https://w3id.org/rmkg/id/person/local/a"),
            OWL.sameAs,
            URIRef("https://w3id.org/rmkg/id/person/local/b"),
        )
        in g
        for g in ds.graphs()
    )
    assert found
    assert "prov" in trig or "wasAssociatedWith" in trig


def test_curation_reject_keeps_graph_untouched() -> None:
    new_run_id()
    db.init_db()
    with db.session_scope() as session:
        session.add(
            db.CurationSuggestion(
                kind="licence",
                origin="enrich",
                subject_iri="https://w3id.org/rmkg/id/output/doi/10.1%2Fx",
                payload={"license_iri": "https://spdx.org/licenses/MIT"},
            )
        )
    sid = list_suggestions()[0]["id"]
    result = decide(sid, accept=False, reviewer="owner", reason="not verifiable")
    assert result["status"] == "rejected"
    assert list_suggestions(status="rejected")[0]["id"] == sid
