"""DCAT 3 catalogue of the datasets in the graph."""

from __future__ import annotations

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCAT, DCTERMS, FOAF, RDF, XSD

from kg.load.store import GraphStore

CATALOG_IRI = URIRef("https://w3id.org/rmkg/id/catalog")

_DATASETS = """
PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT ?d (SAMPLE(?t) AS ?title) (SAMPLE(?desc) AS ?description) (SAMPLE(?doi) AS ?doiv)
       (SAMPLE(?lic) AS ?licence) (SAMPLE(?year) AS ?yearv) (SAMPLE(?issued) AS ?issuedv)
       (GROUP_CONCAT(DISTINCT ?kw; separator="\\u001f") AS ?keywords)
       (GROUP_CONCAT(DISTINCT CONCAT(STR(?c), "\\u001e", ?cname); separator="\\u001f") AS ?creators)
WHERE {
  ?d a rmkg:Dataset .
  OPTIONAL { ?d rmkg:title ?t }
  OPTIONAL { ?d rmkg:description ?desc }
  OPTIONAL { ?d rmkg:doi ?doi }
  OPTIONAL { ?d rmkg:license ?lic }
  OPTIONAL { ?d rmkg:publicationYear ?year }
  OPTIONAL { ?d rmkg:dateIssued ?issued }
  OPTIONAL { ?d rmkg:about/skos:prefLabel ?kw }
  OPTIONAL { ?d rmkg:creator ?c . ?c rmkg:name ?cname }
}
GROUP BY ?d
ORDER BY ?d
LIMIT {limit} OFFSET {offset}
"""


def build_catalog(store: GraphStore, limit: int = 500, offset: int = 0) -> Graph:
    g = Graph()
    g.bind("dcat", DCAT)
    g.bind("dct", DCTERMS)
    g.bind("foaf", FOAF)
    g.add((CATALOG_IRI, RDF.type, DCAT.Catalog))
    g.add(
        (
            CATALOG_IRI,
            DCTERMS.title,
            Literal("Research Metadata Knowledge Graph — dataset catalogue", lang="en"),
        )
    )
    g.add(
        (
            CATALOG_IRI,
            DCTERMS.description,
            Literal("Datasets harvested from open sources and integrated.", lang="en"),
        )
    )
    for row in store.query(_DATASETS.replace("{limit}", str(limit)).replace("{offset}", str(offset))):
        d = URIRef(row["d"])
        g.add((CATALOG_IRI, DCAT.dataset, d))
        g.add((d, RDF.type, DCAT.Dataset))
        if title := row.get("title"):
            g.add((d, DCTERMS.title, Literal(title)))
        if desc := row.get("description"):
            g.add((d, DCTERMS.description, Literal(desc)))
        if doi := row.get("doiv"):
            g.add((d, DCTERMS.identifier, Literal(doi)))
            g.add((d, DCAT.landingPage, URIRef(f"https://doi.org/{doi}")))
        if lic := row.get("licence"):
            g.add((d, DCTERMS.license, URIRef(lic)))
        if issued := row.get("issuedv"):
            g.add((d, DCTERMS.issued, Literal(issued, datatype=XSD.date)))
        elif year := row.get("yearv"):
            g.add((d, DCTERMS.issued, Literal(year, datatype=XSD.gYear)))
        for kw in filter(None, (row.get("keywords") or "").split("\u001f")):
            g.add((d, DCAT.keyword, Literal(kw)))
        for pair in filter(None, (row.get("creators") or "").split("\u001f")):
            iri, _, name = pair.partition("\u001e")
            agent = URIRef(iri)
            g.add((d, DCTERMS.creator, agent))
            g.add((agent, RDF.type, FOAF.Agent))
            g.add((agent, FOAF.name, Literal(name)))
    return g
