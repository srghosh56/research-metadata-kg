"""Integration tests against real services in containers (need Docker).

Run with: uv run pytest -m docker tests/integration
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.docker

ROOT = Path(__file__).parents[2]
OXIGRAPH_IMAGE = "ghcr.io/oxigraph/oxigraph:0.4.9"
POSTGRES_IMAGE = "postgres:16.8-alpine"


@pytest.fixture(scope="module")
def postgres_url():  # type: ignore[no-untyped-def]
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer(POSTGRES_IMAGE, username="kg", password="kg", dbname="kg") as pg:
        yield pg.get_connection_url()


@pytest.fixture(scope="module")
def oxigraph_url():  # type: ignore[no-untyped-def]
    from testcontainers.core.container import DockerContainer

    container = DockerContainer(OXIGRAPH_IMAGE).with_command("serve --location /data --bind 0.0.0.0:7878")
    container.with_exposed_ports(7878)
    with container:
        url = f"http://{container.get_container_host_ip()}:{container.get_exposed_port(7878)}"
        for _ in range(60):
            try:
                if httpx.get(f"{url}/query", params={"query": "ASK {}"}, timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        yield url


def test_alembic_migrations_on_postgres(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", postgres_url)
    result = subprocess.run(
        ["uv", "run", "alembic", "upgrade", "head"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    from sqlalchemy import create_engine, inspect

    tables = set(inspect(create_engine(postgres_url)).get_table_names())
    assert {"harvest_state", "record_state", "run_stats", "curation_suggestions"} <= tables


def test_ops_roundtrip_on_postgres(postgres_url: str) -> None:
    from kg.ops import db

    db.init_db(postgres_url)
    with db.session_scope(postgres_url) as session:
        session.add(
            db.RunStat(run_id="it", source="s", stage="harvest", started_at=db.utcnow(), counts={"n": 1})
        )
    with db.session_scope(postgres_url) as session:
        assert session.query(db.RunStat).filter_by(run_id="it").one().counts == {"n": 1}


def test_remote_store_replace_query_drop(oxigraph_url: str) -> None:
    from kg.load.store import RemoteStore

    store = RemoteStore(oxigraph_url)
    removed, added = store.replace_graph("urn:g1", "<urn:s> <urn:p> <urn:o> .")
    assert (removed, added) == (0, 1)
    assert store.replace_graph("urn:g1", "<urn:s> <urn:p> <urn:o> .") == (1, 1)
    assert store.query("SELECT ?s WHERE { ?s ?p ?o }") == [{"s": "urn:s"}]
    assert "urn:g1" in store.named_graphs()
    assert len(store.rdflib_graph("urn:g1")) == 1
    assert store.drop_graph("urn:g1") == 1
    assert store.graph_size("urn:g1") == 0


def test_api_against_oxigraph_server(oxigraph_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from kg import settings
    from kg.api.app import create_app
    from kg.load.store import RemoteStore

    trig = (ROOT / "tests" / "fixtures" / "sample_graph.trig").read_bytes()
    httpx.post(
        f"{oxigraph_url}/store", content=trig, headers={"Content-Type": "application/trig"}
    ).raise_for_status()
    monkeypatch.setenv("OXIGRAPH_URL", oxigraph_url)
    settings.load_env.cache_clear()
    client = TestClient(create_app(store=RemoteStore(oxigraph_url)))
    assert client.get("/ready").status_code == 200
    rows = client.post("/sparql", json={"query": "SELECT ?d WHERE { ?d a rmkg:Dataset }"}).json()["rows"]
    assert len(rows) == 3
    params: dict[str, str | int] = {"depth": 2, "second_ring": "false"}
    assert client.get("/impact/output/local/cblas", params=params).json()["count"] == 2
