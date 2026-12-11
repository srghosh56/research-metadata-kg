"""Curation queue operations.

Suggestions come from entity resolution, the agent and enrichment. Only a
human accepts or rejects. Accepting writes the proposed triples into the
`curation` named graph (as a TriG file the load stage ships to the store)
with PROV-O provenance naming the reviewer.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from rdflib import Dataset, Literal, URIRef
from rdflib.namespace import OWL, PROV, RDF, XSD

from kg.logging import get_logger
from kg.ontology.ns import RMKG, RMKGI
from kg.ops import db
from kg.settings import data_dir

log = get_logger(__name__)

CURATION_GRAPH = URIRef(f"{RMKGI}graph/curation")


def curation_dataset() -> tuple[Dataset, Any]:
    path = data_dir("curation") / "curation.trig"
    ds = Dataset()
    if path.exists():
        ds.parse(path, format="trig")
    return ds, path


def list_suggestions(status: str = "pending", limit: int = 100) -> list[dict[str, Any]]:
    db.init_db()
    with db.session_scope() as session:
        rows = (
            session.query(db.CurationSuggestion)
            .filter_by(status=status)
            .order_by(db.CurationSuggestion.created_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": r.id,
                "kind": r.kind,
                "origin": r.origin,
                "subject_iri": r.subject_iri,
                "payload": r.payload,
                "confidence": r.confidence,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]


def _triples_for(suggestion: db.CurationSuggestion) -> list[tuple[URIRef, URIRef, Any]]:
    subject = URIRef(suggestion.subject_iri)
    payload = suggestion.payload or {}
    if suggestion.kind == "same_as":
        obj = URIRef(str(payload["object_iri"]))
        return [(subject, OWL.sameAs, obj)]
    if suggestion.kind == "licence":
        return [(subject, RMKG.license, URIRef(str(payload["license_iri"])))]
    if suggestion.kind == "subject":
        return [(subject, RMKG.about, URIRef(str(payload["concept_iri"])))]
    if suggestion.kind == "triple":  # generic: explicit p/o in the payload
        return [(subject, URIRef(str(payload["predicate"])), URIRef(str(payload["object_iri"])))]
    raise ValueError(f"unknown suggestion kind: {suggestion.kind}")


def decide(suggestion_id: int, accept: bool, reviewer: str, reason: str | None = None) -> dict[str, Any]:
    """Accept or reject one pending suggestion (idempotent per status check)."""
    db.init_db()
    with db.session_scope() as session:
        suggestion = session.get(db.CurationSuggestion, suggestion_id)
        if suggestion is None:
            raise KeyError(f"no suggestion {suggestion_id}")
        if suggestion.status != "pending":
            return {"id": suggestion_id, "status": suggestion.status, "changed": False}

        suggestion.status = "accepted" if accept else "rejected"
        suggestion.reviewer = reviewer
        suggestion.reason = reason
        suggestion.decided_at = db.utcnow()

        if accept:
            ds, path = curation_dataset()
            g = ds.graph(CURATION_GRAPH)
            for s, p, o in _triples_for(suggestion):
                g.add((s, p, o))
            activity = URIRef(f"{RMKGI}curation/decision/{suggestion_id}")
            g.add((activity, RDF.type, PROV.Activity))
            g.add(
                (
                    activity,
                    PROV.endedAtTime,
                    Literal(dt.datetime.now(dt.UTC).isoformat(), datatype=XSD.dateTime),
                )
            )
            agent = URIRef(f"{RMKGI}curator/{reviewer}")
            g.add((agent, RDF.type, PROV.Agent))
            g.add((activity, PROV.wasAssociatedWith, agent))
            g.add((CURATION_GRAPH, PROV.wasGeneratedBy, activity))
            path.write_text(ds.serialize(format="trig"), encoding="utf-8")

        return {"id": suggestion_id, "status": suggestion.status, "changed": True}
