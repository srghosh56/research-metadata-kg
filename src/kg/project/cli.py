"""`kg project` commands: Neo4j projection, Cypher/SPARQL comparison, analytics."""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

import typer
import yaml

from kg.settings import PROJECT_ROOT, load_config, load_env

cli_app = typer.Typer(no_args_is_help=True, help="Property-graph projection and graph analytics.")
PAIRS = PROJECT_ROOT / "queries" / "cypher" / "pairs.yaml"


def _neo4j() -> tuple[str, str, str]:
    cfg = load_config().section("neo4j")
    env = load_env()
    return (
        env.neo4j_url or str(cfg.get("url", "bolt://localhost:7687")),
        str(cfg.get("user", "neo4j")),
        env.neo4j_password,
    )


def normalise(rows: list[dict[str, Any]]) -> list[tuple[str, ...]]:
    return sorted(tuple(str(v) for v in row.values()) for row in rows)


@cli_app.command("run")
def run() -> None:
    """Extract the projection by SPARQL and load it into Neo4j (idempotent MERGE)."""
    from kg.load.store import open_store
    from kg.project.projection import extract, load_neo4j

    proj = extract(open_store(read_only=True))
    typer.echo(json.dumps(load_neo4j(proj, *_neo4j())))


@cli_app.command("compare")
def compare(timeout: float = typer.Option(300.0, help="Per-query SPARQL timeout in seconds")) -> None:
    """Run the 12 Cypher queries and their SPARQL twins; report agreement."""
    import time

    from kg.load.guard import guard, run_with_timeout
    from kg.load.store import open_store
    from kg.logging import get_logger
    from kg.project.projection import run_cypher

    log = get_logger(__name__)
    store = open_store(read_only=True)
    results = []
    for pair in yaml.safe_load(PAIRS.read_text(encoding="utf-8")):
        start = time.perf_counter()
        cypher_rows = run_cypher(*_neo4j(), pair["cypher"])
        entry: dict[str, Any] = {
            "id": pair["id"],
            "cypher_rows": len(cypher_rows),
            "cypher_ms": round(1000 * (time.perf_counter() - start), 1),
        }
        if "sparql" in pair:
            start = time.perf_counter()
            query = guard(pair["sparql"], limit=100_000).sparql
            try:
                sparql_rows = run_with_timeout(functools.partial(store.query, query), timeout)
            except TimeoutError:
                entry["sparql_ms"] = None
                entry["sparql_timeout_s"] = timeout
                entry["equal"] = None
            else:
                entry["sparql_ms"] = round(1000 * (time.perf_counter() - start), 1)
                entry["sparql_rows"] = len(sparql_rows)
                entry["equal"] = normalise(cypher_rows) == normalise(sparql_rows)
        log.info("pair compared", **entry)
        results.append(entry)
    out = Path(PROJECT_ROOT / "data" / "eval" / "cypher_vs_sparql.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    typer.echo(json.dumps(results, indent=2))


@cli_app.command("analytics")
def analytics() -> None:
    """Degree/betweenness centrality and communities on the collaboration network."""
    from kg.load.store import open_store
    from kg.project.analytics import run_analytics

    typer.echo(json.dumps(run_analytics(open_store(read_only=True)), indent=2))
