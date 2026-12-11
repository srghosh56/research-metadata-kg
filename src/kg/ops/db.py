"""Operational store: harvest state, run statistics, quality history, curation.

The schema targets PostgreSQL (compose `core` profile) and also runs on SQLite
so that the whole pipeline works on a laptop without Docker. The engine URL
comes from DATABASE_URL; unset means data/ops.sqlite.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy import JSON, DateTime, Engine, Index, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from kg.settings import data_dir, load_env


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {dict[str, Any]: JSON}


class HarvestState(Base):
    """One row per source: where the last incremental harvest stopped."""

    __tablename__ = "harvest_state"

    source: Mapped[str] = mapped_column(String(64), primary_key=True)
    high_water_mark: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class RecordState(Base):
    """Per-record content hash so unchanged records are skipped downstream."""

    __tablename__ = "record_state"

    source: Mapped[str] = mapped_column(String(64), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(512), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | deleted
    raw_path: Mapped[str | None] = mapped_column(Text)
    first_seen_run: Mapped[str | None] = mapped_column(String(32))
    last_changed_run: Mapped[str | None] = mapped_column(String(32))
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class RunStat(Base):
    """Per-run, per-source statistics; also the base series for anomaly detection."""

    __tablename__ = "run_stats"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(64), index=True)
    stage: Mapped[str] = mapped_column(String(32), default="harvest")
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    counts: Mapped[dict[str, Any]] = mapped_column(default=dict)

    __table_args__ = (Index("ix_run_stats_source_stage", "source", "stage"),)


class QualityScore(Base):
    """Quality score per record per run, and aggregates per source."""

    __tablename__ = "quality_scores"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(64), index=True)
    record_id: Mapped[str | None] = mapped_column(String(512))
    score: Mapped[float]
    detail: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CurationSuggestion(Base):
    """Suggestions from entity resolution, the agent and enrichment.

    Only a human accepts or rejects. Accepting writes triples into the
    `curation` named graph with provenance.
    """

    __tablename__ = "curation_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32))  # same_as | licence | subject | other
    origin: Mapped[str] = mapped_column(String(32))  # link | agent | enrich
    subject_iri: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)  # proposed triples + evidence
    confidence: Mapped[float | None]
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    reviewer: Mapped[str | None] = mapped_column(String(128))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class ValidationIssue(Base):
    """SHACL violations per run; the record itself is quarantined on disk."""

    __tablename__ = "validation_issues"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(64))
    record_id: Mapped[str] = mapped_column(String(512))
    severity: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)
    shape: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GraphDiff(Base):
    """Triples added/removed per record graph per run (change feed)."""

    __tablename__ = "graph_diffs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(64))
    graph_iri: Mapped[str] = mapped_column(Text)
    entity_iri: Mapped[str | None] = mapped_column(Text)
    added: Mapped[int] = mapped_column(default=0)
    removed: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EntityCluster(Base):
    """Entity-resolution clusters: one row per member, keyed by cluster id."""

    __tablename__ = "entity_clusters"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    entity_type: Mapped[str] = mapped_column(String(16))  # person | organisation
    cluster_key: Mapped[str] = mapped_column(String(128), index=True)
    member_iri: Mapped[str] = mapped_column(Text)
    canonical_id: Mapped[str | None] = mapped_column(String(128))  # ORCID / ROR when known
    score: Mapped[float | None]
    method: Mapped[str | None] = mapped_column(String(32))  # orcid | ror | rule | classifier


_ENGINE: Engine | None = None
_SESSION_FACTORY: sessionmaker[Session] | None = None


def database_url() -> str:
    env_url = load_env().database_url
    if env_url:
        return env_url
    return f"sqlite:///{data_dir()}/ops.sqlite"


def get_engine(url: str | None = None) -> Engine:
    global _ENGINE, _SESSION_FACTORY
    if _ENGINE is None or url is not None:
        target = url or database_url()
        if target.startswith("sqlite:///"):
            # first run: the directory of the SQLite file may not exist yet
            Path(target.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        # SQLite: harvest and pipeline stages may write concurrently; wait for
        # the lock instead of failing after the 5 s default.
        connect_args = {"timeout": 60} if target.startswith("sqlite") else {}
        _ENGINE = create_engine(target, future=True, connect_args=connect_args)
        _SESSION_FACTORY = sessionmaker(_ENGINE, expire_on_commit=False)
    return _ENGINE


def init_db(url: str | None = None) -> Engine:
    """Create missing tables. Alembic manages real migrations on PostgreSQL;
    create_all keeps the zero-dependency SQLite path working."""
    engine = get_engine(url)
    Base.metadata.create_all(engine)
    return engine


@contextmanager
def session_scope(url: str | None = None) -> Iterator[Session]:
    get_engine(url)
    assert _SESSION_FACTORY is not None
    session = _SESSION_FACTORY()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
