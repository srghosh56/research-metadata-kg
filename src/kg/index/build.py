"""Full and incremental index builds."""

from __future__ import annotations

import datetime as dt
from typing import Any

from kg.index.documents import build_documents
from kg.index.search import Embedder, LocalIndex
from kg.load.store import GraphStore
from kg.logging import get_logger
from kg.ops import db

log = get_logger(__name__)
STATE_KEY = "search-index"


def _mark() -> dt.datetime | None:
    db.init_db()
    with db.session_scope() as session:
        state = session.get(db.HarvestState, STATE_KEY)
        if state is None or not state.high_water_mark:
            return None
        return dt.datetime.fromisoformat(state.high_water_mark)


def _set_mark(when: dt.datetime) -> None:
    with db.session_scope() as session:
        state = session.get(db.HarvestState, STATE_KEY)
        if state is None:
            session.add(db.HarvestState(source=STATE_KEY, high_water_mark=when.isoformat()))
        else:
            state.high_water_mark = when.isoformat()


def changed_entities(since: dt.datetime) -> set[str]:
    """Entities whose record graphs changed (added/removed triples) after `since`."""
    with db.session_scope() as session:
        rows = session.query(db.GraphDiff.entity_iri).filter(db.GraphDiff.created_at > since).all()
    return {r[0] for r in rows if r[0]}


def build_index(store: GraphStore, embedder: Embedder | None, full: bool = False) -> dict[str, Any]:
    db.init_db()
    started = db.utcnow()
    since = None if full else _mark()
    if since is None:
        index = LocalIndex(embedder=embedder)
        docs = build_documents(store)
        index.upsert(docs)
        stats: dict[str, Any] = {"mode": "full", "documents": len(docs)}
    else:
        index = LocalIndex.load(embedder=embedder)
        changed = changed_entities(since)
        docs = build_documents(store, changed) if changed else []
        present = {d.iri for d in docs}
        removed = sum(index.remove(iri) for iri in changed - present)
        index.upsert(docs)
        stats = {
            "mode": "incremental",
            "changed_entities": len(changed),
            "upserted": len(docs),
            "removed": removed,
        }
    index.save()
    _set_mark(started)
    stats["total_documents"] = len(index.docs)
    log.info("index built", stats=stats)
    return stats
