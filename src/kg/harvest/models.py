"""Shared harvester data model."""

from __future__ import annotations

import datetime as dt
import hashlib

from pydantic import BaseModel, Field


class RawRecord(BaseModel):
    """One record exactly as a source returned it, plus identification."""

    source: str
    record_id: str
    format: str  # oai_dc | oai_datacite | datacite_json | schema_jsonld | codemeta | cff
    content: str = ""  # raw XML / JSON text; empty for deletions
    datestamp: str | None = None  # source-reported modification time (ISO 8601)
    deleted: bool = False
    url: str | None = None  # where it came from

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.content.encode("utf-8")).hexdigest()


class HarvestStats(BaseModel):
    """Per-run, per-source outcome counts."""

    source: str
    started_at: dt.datetime
    finished_at: dt.datetime | None = None
    fetched: int = 0
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    deleted: int = 0
    failed: int = 0
    errors: list[str] = Field(default_factory=list)

    @property
    def duration_seconds(self) -> float:
        if self.finished_at is None:
            return 0.0
        return (self.finished_at - self.started_at).total_seconds()

    def counts(self) -> dict[str, float | int]:
        return {
            "fetched": self.fetched,
            "new": self.new,
            "changed": self.changed,
            "unchanged": self.unchanged,
            "deleted": self.deleted,
            "failed": self.failed,
            "duration_seconds": round(self.duration_seconds, 3),
        }
