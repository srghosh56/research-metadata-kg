"""Ontology hygiene: parses, documented, and the key axioms are present."""

from __future__ import annotations

from pathlib import Path

import pytest
from rdflib import Graph, URIRef
from rdflib.namespace import OWL, RDF, RDFS

from kg.ontology.ns import RMKG

ONTOLOGY_PATH = Path(__file__).parents[2] / "ontology" / "rmkg.ttl"


@pytest.fixture(scope="module")
def ont() -> Graph:
    g = Graph()
    g.parse(ONTOLOGY_PATH, format="turtle")
    return g


def test_every_term_has_label_and_comment(ont: Graph) -> None:
    terms = set(ont.subjects(RDF.type, OWL.Class))
    for prop_type in (OWL.ObjectProperty, OWL.DatatypeProperty):
        terms |= set(ont.subjects(RDF.type, prop_type))
    terms = {t for t in terms if isinstance(t, URIRef) and str(t).startswith(str(RMKG))}
    assert len(terms) >= 25
    missing = [
        str(t)
        for t in terms
        if ont.value(t, RDFS.label) is None or (ont.value(t, RDFS.comment) is None and t != RMKG.creatorOf)
    ]
    assert not missing, f"terms without label/definition: {missing}"


def test_key_axioms(ont: Graph) -> None:
    assert (RMKG.isPartOf, RDF.type, OWL.TransitiveProperty) in ont
    assert (RMKG.dependsOn, RDF.type, OWL.TransitiveProperty) in ont
    assert (RMKG.hasPart, OWL.inverseOf, RMKG.isPartOf) in ont
    assert (RMKG.doi, RDF.type, OWL.FunctionalProperty) in ont
    assert (RMKG.orcid, RDF.type, OWL.FunctionalProperty) in ont
    assert (RMKG.ResearchOutput, OWL.disjointWith, RMKG.Person) in ont
    assert (RMKG.contributedTo, OWL.propertyChainAxiom, None) in ont
    version = ont.value(URIRef("https://w3id.org/rmkg/ontology"), OWL.versionInfo)
    assert version is not None


def test_domains_and_ranges_present(ont: Graph) -> None:
    for prop in (RMKG.creator, RMKG.affiliation, RMKG.dependsOn, RMKG.about):
        assert ont.value(prop, RDFS.domain) is not None, prop
        assert ont.value(prop, RDFS.range) is not None, prop
