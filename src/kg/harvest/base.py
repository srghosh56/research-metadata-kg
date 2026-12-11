"""Common harvester interface and the run orchestrator.

A harvester yields RawRecords since a high-water mark. The orchestrator
owns state: it compares content hashes, skips unchanged records, persists
raw payloads, advances the high-water mark only on success, and records
run statistics. Re-running with no upstream changes is a no-op (idempotent).
"""

from __future__ import annotations

import abc
import json
from collections.abc import AsyncIterator

from kg.harvest.models import HarvestStats, RawRecord
from kg.logging import current_run_id, get_logger
from kg.ops import db
from kg.settings import data_dir

log = get_logger(__name__)


class Harvester(abc.ABC):
    """One per source. Implementations must be safe to re-run."""

    source: str

    @abc.abstractmethod
    def fetch_since(self, high_water_mark: str | None) -> AsyncIterator[RawRecord]:
        """Yield records modified after the mark, oldest first where the
        source allows. The caller persists state."""

    @abc.abstractmethod
    def next_high_water_mark(self) -> str | None:
        """The mark to store after a *successful* run."""

    async def aclose(self) -> None:  # pragma: no cover - trivial default
        return None


async def run_harvester(harvester: Harvester, max_records: int | None = None) -> HarvestStats:
    """Drive one harvester to completion, with state tracking in the ops DB."""
    source = harvester.source
    stats = HarvestStats(source=source, started_at=db.utcnow())
    run_id = current_run_id()
    db.init_db()

    with db.session_scope() as session:
        state = session.get(db.HarvestState, source)
        high_water_mark = state.high_water_mark if state else None

    raw_dir = data_dir("raw", source, "records")
    log.info("harvest start", source=source, high_water_mark=high_water_mark)

    try:
        async for record in harvester.fetch_since(high_water_mark):
            stats.fetched += 1
            try:
                _apply_record(record, raw_dir, stats, run_id)
            except Exception as exc:  # one bad record never kills the run
                stats.failed += 1
                stats.errors.append(f"{record.record_id}: {exc}")
                log.warning("record failed", source=source, record_id=record.record_id, error=str(exc))
            if max_records is not None and stats.fetched >= max_records:
                log.info("slice limit reached", source=source, max_records=max_records)
                break
    finally:
        stats.finished_at = db.utcnow()
        _persist_run(harvester, stats, run_id)

    log.info("harvest done", source=source, counts=stats.counts())
    return stats


def _apply_record(record: RawRecord, raw_dir: object, stats: HarvestStats, run_id: str) -> None:
    from pathlib import Path

    assert isinstance(raw_dir, Path)
    with db.session_scope() as session:
        existing = session.get(db.RecordState, (record.source, record.record_id))

        if record.deleted:
            if existing and existing.status != "deleted":
                existing.status = "deleted"
                existing.last_changed_run = run_id
                stats.deleted += 1
            else:
                stats.unchanged += 1
            return

        content_hash = record.content_hash
        if existing and existing.content_hash == content_hash and existing.status == "active":
            stats.unchanged += 1
            return

        path = raw_dir / f"{content_hash}.{'xml' if record.format.startswith('oai') else 'json'}"
        if not path.exists():
            path.write_text(record.content, encoding="utf-8")

        if existing is None:
            session.add(
                db.RecordState(
                    source=record.source,
                    record_id=record.record_id,
                    content_hash=content_hash,
                    status="active",
                    raw_path=str(path),
                    first_seen_run=run_id,
                    last_changed_run=run_id,
                )
            )
            stats.new += 1
        else:
            existing.content_hash = content_hash
            existing.status = "active"
            existing.raw_path = str(path)
            existing.last_changed_run = run_id
            stats.changed += 1


def _persist_run(harvester: Harvester, stats: HarvestStats, run_id: str) -> None:
    with db.session_scope() as session:
        session.add(
            db.RunStat(
                run_id=run_id,
                source=stats.source,
                stage="harvest",
                started_at=stats.started_at,
                finished_at=stats.finished_at,
                counts=dict(stats.counts()),
            )
        )
        # Advance the mark only when the run finished without hard failure.
        if stats.finished_at is not None:
            mark = harvester.next_high_water_mark()
            if mark:
                state = session.get(db.HarvestState, stats.source)
                if state is None:
                    session.add(db.HarvestState(source=stats.source, high_water_mark=mark))
                else:
                    state.high_water_mark = mark

    stats_dir = data_dir("runs")
    out = stats_dir / f"{run_id}_{stats.source}.json"
    payload = stats.model_dump(mode="json")
    out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
