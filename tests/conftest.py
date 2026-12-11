"""Shared test setup: every test runs against a temporary data dir and DB."""

from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    """Point KG_DATA_DIR and the ops DB at a per-test temp directory."""
    from kg.ops import db as kgdb

    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path / "data"))
    kgdb._ENGINE = None
    kgdb._SESSION_FACTORY = None
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/ops.sqlite")
    # load_env is cached; clear so DATABASE_URL takes effect.
    from kg import settings

    settings.load_env.cache_clear()
    yield
    settings.load_env.cache_clear()
    kgdb._ENGINE = None
    kgdb._SESSION_FACTORY = None


@pytest.fixture()
def fixtures_dir() -> Path:
    return FIXTURES
