"""Change-impact analysis over the graph.

Starting from an entity (a software release, dataset, organisation, person or
subject concept), walk the links along which a change propagates, hop by hop
with one SPARQL query per frontier node, so every affected entity comes with
the exact path that explains it. A second ring adds outputs that share
creators or organisations with the first ring.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from kg.load.store import GraphStore, open_store
from kg.ops import db
from kg.settings import load_config

RMKG = "https://w3id.org/rmkg/ontology#"
SKOS = "http://www.w3.org/2004/02/skos/core#"

# How strongly a change propagates along each link (used for ranking only).
LINK_WEIGHTS: dict[str, float] = {
    "dependsOn": 1.0,
    "derivedFrom": 0.9,
    "isPartOf": 0.9,
    "newVersionOf": 0.8,
    "siblingVersion": 0.7,
    "supplementTo": 0.7,
    "supplementedBy": 0.6,
    "about": 0.6,
    "narrower": 0.6,
    "references": 0.5,
    "creatorOf": 0.5,
    "affiliatedCreatorOf": 0.4,
    "sharedCreator": 0.3,
    "sharedOrganisation": 0.2,
}

# One hop: (neighbour, link) pairs along which a change at ?n propagates.
# "in" links: the neighbour points at the changed node (it depends on it).
_HOP_QUERY = """
PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT DISTINCT ?nb ?link WHERE {{
  {{ ?nb rmkg:dependsOn <{n}> . BIND("dependsOn" AS ?link) }}
  UNION {{ ?nb rmkg:derivedFrom <{n}> . BIND("derivedFrom" AS ?link) }}
  UNION {{ ?nb rmkg:newVersionOf <{n}> . BIND("newVersionOf" AS ?link) }}
  UNION {{ ?nb rmkg:references <{n}> . BIND("references" AS ?link) }}
  UNION {{ ?nb rmkg:supplementTo <{n}> . BIND("supplementTo" AS ?link) }}
  UNION {{ <{n}> rmkg:supplementTo ?nb . BIND("supplementedBy" AS ?link) }}
  UNION {{ <{n}> rmkg:isPartOf ?nb . BIND("isPartOf" AS ?link) }}
  UNION {{ ?nb rmkg:hasPart <{n}> . BIND("isPartOf" AS ?link) }}
  UNION {{ <{n}> rmkg:isVersionOf ?c . ?nb rmkg:isVersionOf ?c . FILTER(?nb != <{n}>)
           BIND("siblingVersion" AS ?link) }}
  UNION {{ ?nb rmkg:about <{n}> . BIND("about" AS ?link) }}
  UNION {{ ?nb skos:broader <{n}> . BIND("narrower" AS ?link) }}
  UNION {{ ?nb rmkg:creator <{n}> . BIND("creatorOf" AS ?link) }}
  UNION {{ ?p rmkg:affiliation <{n}> . ?nb rmkg:creator ?p . BIND("affiliatedCreatorOf" AS ?link) }}
}} LIMIT {limit}
"""

_SECOND_RING_QUERY = """
PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
SELECT DISTINCT ?nb ?via ?link WHERE {{
  {{ <{n}> rmkg:creator ?via . ?nb rmkg:creator ?via . BIND("sharedCreator" AS ?link) }}
  UNION
  {{ <{n}> rmkg:creator/rmkg:affiliation ?via . ?nb rmkg:creator/rmkg:affiliation ?via .
     BIND("sharedOrganisation" AS ?link) }}
  FILTER(?nb != <{n}>)
}} LIMIT {limit}
"""

_LABEL_QUERY = """
PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT ?label ?type WHERE {{
  OPTIONAL {{ <{n}> rmkg:title|rmkg:name|skos:prefLabel ?label }}
  OPTIONAL {{ <{n}> a ?type }}
}} LIMIT 5
"""


@dataclass
class Step:
    source: str
    link: str
    target: str
    via: str | None = None

    def as_dict(self) -> dict[str, str]:
        out = {"from": self.source, "link": self.link, "to": self.target}
        if self.via:
            out["via"] = self.via
        return out


@dataclass
class Affected:
    iri: str
    ring: int
    distance: int
    path: list[Step] = field(default_factory=list)
    label: str | None = None
    types: list[str] = field(default_factory=list)

    @property
    def score(self) -> float:
        value = 1.0
        for step in self.path:
            value *= LINK_WEIGHTS.get(step.link, 0.1)
        return round(value, 4)

    def as_dict(self) -> dict[str, Any]:
        return {
            "iri": self.iri,
            "label": self.label,
            "types": self.types,
            "ring": self.ring,
            "distance": self.distance,
            "score": self.score,
            "link_types": [s.link for s in self.path],
            "path": [s.as_dict() for s in self.path],
        }


def _label(store: GraphStore, iri: str) -> tuple[str | None, list[str]]:
    rows = store.query(_LABEL_QUERY.format(n=iri))
    label = next((r["label"] for r in rows if "label" in r), None)
    types = sorted({r["type"].removeprefix(RMKG) for r in rows if "type" in r and r["type"].startswith(RMKG)})
    return label, types


def impact(
    start_iri: str,
    max_depth: int | None = None,
    max_results: int | None = None,
    second_ring: bool = True,
    store: GraphStore | None = None,
) -> dict[str, Any]:
    cfg = load_config().section("impact")
    max_depth = max_depth or int(cfg.get("max_depth", 4))
    max_results = max_results or int(cfg.get("max_results", 200))
    store = store or open_store()

    found: dict[str, Affected] = {}
    frontier: list[tuple[str, list[Step]]] = [(start_iri, [])]
    for depth in range(1, max_depth + 1):
        next_frontier: list[tuple[str, list[Step]]] = []
        for node, path in frontier:
            rows = store.query(_HOP_QUERY.format(n=node, limit=max_results))
            rows.sort(key=lambda r: -LINK_WEIGHTS.get(r.get("link", ""), 0.0))
            for row in rows:
                nb, link = row.get("nb"), row.get("link")
                if not nb or not link or nb == start_iri or nb in found:
                    continue
                new_path = [*path, Step(node, link, nb)]
                found[nb] = Affected(iri=nb, ring=1, distance=depth, path=new_path)
                next_frontier.append((nb, new_path))
                if len(found) >= max_results:
                    break
        frontier = next_frontier
        if not frontier or len(found) >= max_results:
            break

    if second_ring and len(found) < max_results:
        seeds = [start_iri, *[a.iri for a in found.values()]]
        for seed in seeds:
            seed_path = found[seed].path if seed in found else []
            rows = store.query(_SECOND_RING_QUERY.format(n=seed, limit=max_results))
            # strongest explanation first (shared creator beats shared organisation)
            rows.sort(key=lambda r: -LINK_WEIGHTS.get(r.get("link", ""), 0.0))
            for row in rows:
                nb, link, via = row.get("nb"), row.get("link"), row.get("via")
                if not nb or not link or nb == start_iri or nb in found:
                    continue
                path = [*seed_path, Step(seed, link, nb, via=via)]
                found[nb] = Affected(iri=nb, ring=2, distance=len(path), path=path)
                if len(found) >= max_results:
                    break
            if len(found) >= max_results:
                break

    ranked = sorted(found.values(), key=lambda a: (a.ring, a.distance, -a.score, a.iri))
    for item in ranked:
        item.label, item.types = _label(store, item.iri)
    start_label, start_types = _label(store, start_iri)
    return {
        "start": {"iri": start_iri, "label": start_label, "types": start_types},
        "max_depth": max_depth,
        "count": len(ranked),
        "affected": [a.as_dict() for a in ranked],
    }


def changes_since(entity_iri: str, since_run_id: str | None = None) -> list[dict[str, Any]]:
    """Graph diffs touching an entity after a given run (exclusive)."""
    db.init_db()
    with db.session_scope() as session:
        query = session.query(db.GraphDiff).filter(db.GraphDiff.entity_iri == entity_iri)
        if since_run_id:
            first = (
                session.query(db.GraphDiff.created_at)
                .filter(db.GraphDiff.run_id == since_run_id)
                .order_by(db.GraphDiff.created_at.desc())
                .first()
            )
            if first is not None:
                query = query.filter(db.GraphDiff.created_at > first[0])
        rows = query.order_by(db.GraphDiff.created_at).all()
        return [
            {
                "run_id": r.run_id,
                "source": r.source,
                "graph": r.graph_iri,
                "added": r.added,
                "removed": r.removed,
                "at": r.created_at.isoformat(),
            }
            for r in rows
        ]
