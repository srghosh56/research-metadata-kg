"""SKOS vocabulary linking tests on a tiny thesaurus stub."""

from __future__ import annotations

from rdflib import Graph, URIRef
from rdflib.namespace import SKOS

from kg.map.vocab import label_index, link_keywords

STUB = """
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
<http://vocabularies.unesco.org/thesaurus/concept1> a skos:Concept ;
    skos:prefLabel "Oceanography"@en , "Océanographie"@fr ;
    skos:altLabel "Ocean science"@en .
<http://vocabularies.unesco.org/thesaurus/concept2> a skos:Concept ;
    skos:prefLabel "Climatology"@en .
"""

RECORD = """
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix rmkg: <https://w3id.org/rmkg/ontology#> .
<urn:o> rmkg:about <https://w3id.org/rmkg/id/subject/oceanography> ,
                   <https://w3id.org/rmkg/id/subject/ocean-science> ,
                   <https://w3id.org/rmkg/id/subject/rse> .
<https://w3id.org/rmkg/id/subject/oceanography> a skos:Concept ; skos:prefLabel "oceanography"@en .
<https://w3id.org/rmkg/id/subject/ocean-science> a skos:Concept ; skos:prefLabel "Ocean Science"@en .
<https://w3id.org/rmkg/id/subject/rse> a skos:Concept ; skos:prefLabel "rse"@en .
"""


def test_label_index_prefers_preflabel_and_english() -> None:
    index = label_index(Graph().parse(data=STUB, format="turtle"))
    assert index["oceanography"] == URIRef("http://vocabularies.unesco.org/thesaurus/concept1")
    assert index["ocean science"] == URIRef("http://vocabularies.unesco.org/thesaurus/concept1")
    assert "oceanographie" not in index


def test_link_keywords_exact_matches_only() -> None:
    index = label_index(Graph().parse(data=STUB, format="turtle"))
    links = link_keywords([Graph().parse(data=RECORD, format="turtle")], index)
    assert len(links) == 2
    targets = set(links.objects(None, SKOS.exactMatch))
    assert targets == {URIRef("http://vocabularies.unesco.org/thesaurus/concept1")}
