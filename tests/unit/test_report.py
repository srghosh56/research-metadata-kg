"""RESULTS report generation from stored stats and eval JSON."""

from __future__ import annotations

import json
from pathlib import Path

from kg.ops import db
from kg.ops.report import build
from kg.settings import data_dir


def test_report_renders_from_stored_data() -> None:
    db.init_db()
    with db.session_scope() as session:
        session.add(
            db.RunStat(
                run_id="r1",
                source="s1",
                stage="harvest",
                started_at=db.utcnow(),
                finished_at=db.utcnow(),
                counts={"fetched": 5, "new": 5, "failed": 0, "duration_seconds": 1.5},
            )
        )
        session.add(db.RecordState(source="s1", record_id="a", content_hash="h", status="active"))
        session.add(db.QualityScore(run_id="r1", source="s1", record_id="a", score=0.5, detail={}))
    (data_dir("eval") / "cq_inference.json").write_text(
        json.dumps([{"cq": "cq01", "without_inference": 1, "with_inference": 2, "changed": True}])
    )
    text = build()
    assert "| s1 | 5 | 5 | 0 | 1.5 | 1 |" in text
    assert "cq01" in text and "yes" in text
    assert "Not measured yet" in text  # entity resolution / agent reports absent


def test_write_keeps_text_outside_markers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from kg.ops.report import END, START, write

    target = tmp_path / "R.md"
    target.write_text(f"# Intro\n\n{START}\nold\n{END}\n\n## Analysis\nkept\n")
    write(target, ["reasoning"])
    text = target.read_text()
    assert text.startswith("# Intro") and text.endswith("## Analysis\nkept\n") and "old" not in text


def test_write_creates_missing_folder(tmp_path: Path) -> None:
    from kg.ops.report import write

    assert write(tmp_path / "new" / "report.md", ["harvest"]).exists()
