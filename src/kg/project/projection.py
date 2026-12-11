"""Property-graph projection of the RDF graph (Neo4j).

Nodes: Output (with kind Dataset/Software/Publication/OtherOutput), Person,
Organization, Subject. Relationships: CREATED (Person→Output),
AFFILIATED_WITH (Person→Organization), ABOUT (Output→Subject), DEPENDS_ON,
DERIVED_FROM, PART_OF and RELATED_TO (Output→Output; RELATED_TO carries the
original link type: supplementTo, references, newVersionOf, isVersionOf).

Loading is idempotent: MERGE on `iri` under uniqueness constraints.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from kg.load.store import GraphStore
from kg.logging import get_logger

log = get_logger(__name__)

_PREFIX = """PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
"""

NODE_QUERIES = {
    "Output": _PREFIX
    + """SELECT ?iri (SAMPLE(?k) AS ?kind) (SAMPLE(?t) AS ?title) (SAMPLE(?y) AS ?year)
           (SAMPLE(?doi) AS ?doiv)
    WHERE {
      ?iri a ?k . FILTER(?k IN (rmkg:Dataset, rmkg:Software, rmkg:Publication, rmkg:OtherOutput))
      OPTIONAL { ?iri rmkg:title ?t }
      OPTIONAL { ?iri rmkg:publicationYear ?y }
      OPTIONAL { ?iri rmkg:doi ?doi }
    } GROUP BY ?iri""",
    "Person": _PREFIX
    + """SELECT ?iri (SAMPLE(?n) AS ?name) (SAMPLE(?o) AS ?orcid) WHERE {
      ?iri a rmkg:Person . OPTIONAL { ?iri rmkg:name ?n } OPTIONAL { ?iri rmkg:orcid ?o }
    } GROUP BY ?iri""",
    "Organization": _PREFIX
    + """SELECT ?iri (SAMPLE(?n) AS ?name) (SAMPLE(?r) AS ?ror) WHERE {
      ?iri a rmkg:Organization . OPTIONAL { ?iri rmkg:name ?n } OPTIONAL { ?iri rmkg:ror ?r }
    } GROUP BY ?iri""",
    "Subject": _PREFIX
    + """SELECT ?iri (SAMPLE(?l) AS ?label) WHERE {
      ?x rmkg:about ?iri . OPTIONAL { ?iri skos:prefLabel ?l }
    } GROUP BY ?iri""",
}

# (relationship type, source label, target label, SPARQL pattern binding ?s ?t, optional ?link)
REL_SPECS: list[tuple[str, str, str, str]] = [
    ("CREATED", "Person", "Output", "?t rmkg:creator ?s . ?s a rmkg:Person ."),
    ("AFFILIATED_WITH", "Person", "Organization", "?s rmkg:affiliation ?t ."),
    ("ABOUT", "Output", "Subject", "?s rmkg:about ?t ."),
    ("DEPENDS_ON", "Output", "Output", "?s rmkg:dependsOn ?t ."),
    ("DERIVED_FROM", "Output", "Output", "?s rmkg:derivedFrom ?t ."),
    ("PART_OF", "Output", "Output", "{ ?s rmkg:isPartOf ?t } UNION { ?t rmkg:hasPart ?s }"),
    (
        "RELATED_TO",
        "Output",
        "Output",
        """VALUES ?p { rmkg:supplementTo rmkg:references rmkg:newVersionOf rmkg:isVersionOf }
           ?s ?p ?t . BIND(STRAFTER(STR(?p), "#") AS ?link)""",
    ),
]


@dataclass
class Projection:
    nodes: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    rels: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def counts(self) -> dict[str, int]:
        return {
            **{f"node:{k}": len(v) for k, v in self.nodes.items()},
            **{f"rel:{k}": len(v) for k, v in self.rels.items()},
        }


def extract(store: GraphStore) -> Projection:
    proj = Projection()
    for label, query in NODE_QUERIES.items():
        rows: list[dict[str, Any]] = list(store.query(query))
        if label == "Output":
            for r in rows:
                r["kind"] = r.get("kind", "").rsplit("#", 1)[-1]
                if "doiv" in r:
                    r["doi"] = r.pop("doiv")
                year = str(r.get("year", ""))
                if year[:4].isdigit():
                    r["year"] = int(year[:4])
        proj.nodes[label] = rows
    known = {label: {r["iri"] for r in rows} for label, rows in proj.nodes.items()}
    for rel, src, dst, pattern in REL_SPECS:
        query = _PREFIX + f"SELECT DISTINCT ?s ?t ?link WHERE {{ {pattern} }}"
        rows = [
            {"s": r["s"], "t": r["t"], **({"link": r["link"]} if r.get("link") else {})}
            for r in store.query(query)
            if r["s"] in known[src] and r["t"] in known[dst]
        ]
        proj.rels[rel] = rows
    return proj


def _batches(rows: list[dict[str, Any]], size: int) -> Iterator[list[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def load_neo4j(
    proj: Projection, uri: str, user: str, password: str, batch_size: int = 2000
) -> dict[str, int]:
    """Batch-load with the official driver; constraints first, then MERGE."""
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        with driver.session() as session:
            for label in proj.nodes:
                session.run(
                    f"CREATE CONSTRAINT {label.lower()}_iri IF NOT EXISTS "
                    f"FOR (n:{label}) REQUIRE n.iri IS UNIQUE"
                )
            for label, rows in proj.nodes.items():
                for batch in _batches(rows, batch_size):
                    session.run(
                        f"UNWIND $rows AS row MERGE (n:{label} {{iri: row.iri}}) SET n += row", rows=batch
                    )
            for rel, src, dst, _pattern in REL_SPECS:
                # RELATED_TO keeps the original link type as a property, so one
                # pair can carry several RELATED_TO edges (e.g. supplement + reference).
                merge = (
                    "MERGE (a)-[:RELATED_TO {link: row.link}]->(b)"
                    if rel == "RELATED_TO"
                    else f"MERGE (a)-[:{rel}]->(b)"
                )
                for batch in _batches(proj.rels.get(rel, []), batch_size):
                    session.run(
                        f"UNWIND $rows AS row MATCH (a:{src} {{iri: row.s}}) "
                        f"MATCH (b:{dst} {{iri: row.t}}) {merge}",
                        rows=batch,
                    )
    finally:
        driver.close()
    return proj.counts()


def run_cypher(uri: str, user: str, password: str, query: str) -> list[dict[str, Any]]:
    from neo4j import GraphDatabase

    with GraphDatabase.driver(uri, auth=(user, password)) as driver, driver.session() as session:
        return [record.data() for record in session.run(query)]
