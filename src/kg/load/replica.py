"""Read-replica comparison: run the example queries on Oxigraph and on a
SPARQL endpoint (QLever), check result equality and benchmark latency."""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
from typing import Any

import httpx

from kg.load.guard import guard
from kg.load.store import GraphStore
from kg.settings import PROJECT_ROOT, data_dir


def endpoint_query(url: str, sparql: str, timeout: float = 120.0) -> list[dict[str, str]]:
    response = httpx.post(
        url, data={"query": sparql}, headers={"Accept": "application/sparql-results+json"}, timeout=timeout
    )
    response.raise_for_status()
    payload = response.json()
    if "boolean" in payload:
        return [{"ask": str(bool(payload["boolean"])).lower()}]
    return [{k: v["value"] for k, v in row.items()} for row in payload["results"]["bindings"]]


def _normalise(rows: list[dict[str, str]]) -> list[tuple[str, ...]]:
    return sorted(tuple(sorted(f"{k}={v}" for k, v in row.items())) for row in rows)


def _timed(fn: Any, repeats: int) -> tuple[list[float], Any]:
    times: list[float] = []
    result = None
    for _ in range(repeats):
        start = time.perf_counter()
        result = fn()
        times.append(time.perf_counter() - start)
    return times, result


def compare(store: GraphStore, replica_url: str, repeats: int = 5) -> dict[str, Any]:
    rows_out: list[dict[str, Any]] = []
    for path in sorted((PROJECT_ROOT / "queries" / "examples").glob("ex*.rq")):
        sparql = guard(path.read_text(encoding="utf-8"), limit=100_000).sparql
        ox_times, ox_rows = _timed(lambda q=sparql: store.query(q), repeats)
        ql_times, ql_rows = _timed(lambda q=sparql: endpoint_query(replica_url, q), repeats)
        rows_out.append(
            {
                "query": path.stem,
                "rows_oxigraph": len(ox_rows),
                "rows_replica": len(ql_rows),
                "equal": _normalise(ox_rows) == _normalise(ql_rows),
                "oxigraph_median_ms": round(1000 * statistics.median(ox_times), 1),
                "replica_median_ms": round(1000 * statistics.median(ql_times), 1),
                "oxigraph_max_ms": round(1000 * max(ox_times), 1),
                "replica_max_ms": round(1000 * max(ql_times), 1),
            }
        )

    def p95(values: list[float]) -> float:
        ordered = sorted(values)
        return ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]

    report = {
        "replica_url": replica_url,
        "queries": rows_out,
        "equal": sum(r["equal"] for r in rows_out),
        "oxigraph_median_of_medians_ms": statistics.median(r["oxigraph_median_ms"] for r in rows_out),
        "replica_median_of_medians_ms": statistics.median(r["replica_median_ms"] for r in rows_out),
        "oxigraph_p95_ms": p95([r["oxigraph_median_ms"] for r in rows_out]),
        "replica_p95_ms": p95([r["replica_median_ms"] for r in rows_out]),
    }
    out: Path = data_dir("eval") / "replica_comparison.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
