"""Tests for settings, structured logging and the operational store."""

from __future__ import annotations

import json
import logging

from kg import logging as kglog
from kg.ops import db
from kg.settings import load_config


def test_config_loads_and_exposes_sections() -> None:
    cfg = load_config()
    assert cfg.namespace.startswith("https://")
    assert "zenodo_oai" in cfg.sources
    assert cfg.slice_config("tiny").max_records_per_source <= 1000
    assert cfg.section("harvest")["raw_cache_dir"] == "data/raw"
    assert cfg.section("nonexistent") == {}


def test_json_logging_includes_run_id_and_context(capsys) -> None:  # type: ignore[no-untyped-def]
    kglog.configure(level=logging.INFO)
    run_id = kglog.new_run_id()
    log = kglog.get_logger("test")
    log.info("hello", source="zenodo", count=3)
    line = capsys.readouterr().err.strip().splitlines()[-1]
    payload = json.loads(line)
    assert payload["message"] == "hello"
    assert payload["run_id"] == run_id
    assert payload["source"] == "zenodo"
    assert payload["count"] == 3


def test_ops_db_round_trip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    url = f"sqlite:///{tmp_path}/ops.sqlite"
    db.init_db(url)
    with db.session_scope(url) as session:
        session.add(db.HarvestState(source="zenodo_oai", high_water_mark="2024-01-01T00:00:00Z"))
        session.add(
            db.RunStat(
                run_id="abc123",
                source="zenodo_oai",
                stage="harvest",
                started_at=db.utcnow(),
                counts={"fetched": 10, "new": 4},
            )
        )
    with db.session_scope(url) as session:
        state = session.get(db.HarvestState, "zenodo_oai")
        assert state is not None and state.high_water_mark == "2024-01-01T00:00:00Z"
        stat = session.query(db.RunStat).one()
        assert stat.counts["new"] == 4
