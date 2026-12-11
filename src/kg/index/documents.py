"""Search documents built from the graph by SPARQL (one per research output)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from kg.load.store import GraphStore

_BASE_QUERY = """
PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
SELECT ?o ?type (SAMPLE(?t) AS ?title) (SAMPLE(?d) AS ?description) (SAMPLE(?lic) AS ?licence)
       (SAMPLE(?y) AS ?year)
WHERE {
  {values}
  ?o a ?type . FILTER(?type IN (rmkg:Dataset, rmkg:Software, rmkg:Publication, rmkg:OtherOutput))
  OPTIONAL { ?o rmkg:title ?t }
  OPTIONAL { ?o rmkg:description ?d }
  OPTIONAL { ?o rmkg:license ?lic }
  OPTIONAL { ?o rmkg:publicationYear ?y }
}
GROUP BY ?o ?type
"""

# One query per multi-valued field: joining them in one query multiplies rows
# (122 creators x organisations x subjects for a single consortium record).
_FIELD_QUERIES = {
    "creators": "?o rmkg:creator ?c . ?c rmkg:name ?v",
    "organisations": "?o rmkg:creator/rmkg:affiliation ?org . ?org rmkg:name ?v",
    "subjects": "?o rmkg:about ?s . ?s skos:prefLabel ?v",
}
_FIELD_TEMPLATE = """
PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT ?o (GROUP_CONCAT(DISTINCT ?v; separator="\\u001f") AS ?vals) WHERE {{ {values} {pattern} }} GROUP BY ?o
"""

_TYPE_PRIORITY = ["Dataset", "Software", "Publication", "OtherOutput"]


@dataclass
class SearchDoc:
    iri: str
    type: str
    title: str = ""
    description: str = ""
    licence: str | None = None
    year: int | None = None
    creators: list[str] = field(default_factory=list)
    organisations: list[str] = field(default_factory=list)
    subjects: list[str] = field(default_factory=list)

    def text(self) -> str:
        """The text that is indexed for full-text and embedded for dense search."""
        return " \n".join(
            filter(
                None,
                [self.title, self.description[:2000], " ; ".join(self.subjects), " ; ".join(self.creators)],
            )
        )

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _split(value: str | None) -> list[str]:
    return sorted({v for v in (value or "").split("\u001f") if v})


def build_documents(store: GraphStore, iris: set[str] | None = None) -> list[SearchDoc]:
    """All outputs (or only `iris`, for incremental updates) as search documents.
    An output typed by several sources (e.g. OtherOutput in oai_dc and Dataset
    in DataCite) gets its most specific type."""
    values = "VALUES ?o { " + " ".join(f"<{i}>" for i in sorted(iris)) + " }" if iris else ""
    by_iri: dict[str, SearchDoc] = {}
    for row in store.query(_BASE_QUERY.replace("{values}", values)):
        iri = row["o"]
        kind = row["type"].rsplit("#", 1)[-1]
        year = row.get("year", "")
        doc = SearchDoc(
            iri=iri,
            type=kind,
            title=row.get("title", ""),
            description=row.get("description", ""),
            licence=row.get("licence"),
            year=int(year[:4]) if year[:4].isdigit() else None,
        )
        previous = by_iri.get(iri)
        if previous is None or _TYPE_PRIORITY.index(kind) < _TYPE_PRIORITY.index(previous.type):
            by_iri[iri] = doc
    for name, pattern in _FIELD_QUERIES.items():
        for row in store.query(_FIELD_TEMPLATE.format(values=values, pattern=pattern)):
            target = by_iri.get(row["o"])
            if target is not None:
                setattr(target, name, _split(row.get("vals")))
    return sorted(by_iri.values(), key=lambda d: d.iri)
