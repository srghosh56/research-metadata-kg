"""NL→SPARQL agent evaluation.

Benchmark file: queries/eval/nl2sparql.yaml
  questions:     60 items {id, level, question, gold} — gold SPARQL defines the answer
  tools:         items {id, question, expected_intent} for impact / curation routing
  out_of_scope:  10 prompts that must be refused

Metrics per context mode (ablation: none | ontology | full):
  execution accuracy  strict: predicted result set == gold result set (rows compared as
                      value sets, order-insensitive); lenient: every gold row is contained
                      in a distinct predicted row and row counts match
  validity            the final query passed the guard and executed
  repair rate         share of questions that needed more than one generation
  tool selection      routed intent == expected intent (sparql questions + tool items)
  refusal accuracy    out-of-scope prompts refused
  latency, LLM calls  per question (median / p95; mean calls)
"""

from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path
from typing import Any

import yaml

from kg.agent.graph import ContextMode, GraphAgent
from kg.agent.llm import LLM
from kg.load.guard import guard
from kg.load.store import GraphStore
from kg.logging import get_logger
from kg.settings import PROJECT_ROOT, data_dir

log = get_logger(__name__)

BENCHMARK = PROJECT_ROOT / "queries" / "eval" / "nl2sparql.yaml"
REVIEW_CSV = PROJECT_ROOT / "docs" / "labels" / "nl2sparql_review.csv"


def load_benchmark(path: Path = BENCHMARK) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def _row_sets(rows: list[dict[str, str]]) -> list[frozenset[str]]:
    return [frozenset(v for v in row.values()) for row in rows]


def result_match(gold: list[dict[str, str]], pred: list[dict[str, str]]) -> tuple[bool, bool]:
    """(strict, lenient) result-set equivalence, ignoring variable names, row
    order and duplicate rows (the union default graph repeats a fact once per
    source graph; a repeated identical row is not a different answer — a wrong
    COUNT still is)."""
    g, p = list(set(_row_sets(gold))), list(set(_row_sets(pred)))
    strict = sorted(map(sorted, g)) == sorted(map(sorted, p))
    lenient = False
    if len(g) == len(p):
        remaining = list(p)
        lenient = True
        for row in g:
            hit = next((i for i, cand in enumerate(remaining) if row <= cand), None)
            if hit is None:
                lenient = False
                break
            remaining.pop(hit)
    return strict, lenient or strict


def check_gold(store: GraphStore, bench: dict[str, Any]) -> list[dict[str, Any]]:
    """Every gold query must run and return rows; doubtful ones go to the review CSV."""
    report = []
    for item in bench["questions"]:
        status, rows, note = "ok", [], ""
        try:
            rows = store.query(guard(item["gold"], limit=10_000).sparql)
        except Exception as exc:
            status, note = "error", str(exc)[:200]
        if status == "ok" and not rows:
            status, note = "empty", "gold query returns no rows on the current slice"
        elif status == "ok" and len(rows) >= 10_000:
            status, note = "truncated", "gold result hit the 10k cap"
        report.append({"id": item["id"], "status": status, "rows": len(rows), "note": note})
    return report


def write_review(gold_report: list[dict[str, Any]], bench: dict[str, Any]) -> int:
    """Doubtful gold queries (failing, empty, truncated, or flagged in the
    benchmark) for manual review."""
    flagged = {q["id"]: q.get("review_note", "") for q in bench["questions"] if q.get("review_note")}
    by_id = {q["id"]: q for q in bench["questions"]}
    rows = [r for r in gold_report if r["status"] != "ok" or r["id"] in flagged]
    REVIEW_CSV.parent.mkdir(parents=True, exist_ok=True)
    with REVIEW_CSV.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "level", "question", "status", "rows", "note", "my_verdict"])
        for r in rows:
            q = by_id[r["id"]]
            note = "; ".join(filter(None, [r["note"], flagged.get(r["id"], "")]))
            writer.writerow([r["id"], q["level"], q["question"], r["status"], r["rows"], note, ""])
    return len(rows)


def _pct(values: list[bool]) -> float:
    return round(100.0 * sum(values) / len(values), 1) if values else 0.0


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))], 3)


def evaluate(
    store: GraphStore,
    llm: LLM,
    modes: tuple[ContextMode, ...] = ("none", "ontology", "full"),
    bench: dict[str, Any] | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    bench = bench or load_benchmark()
    questions = bench["questions"][:limit] if limit else bench["questions"]
    gold_rows: dict[str, list[dict[str, str]]] = {}
    for item in questions:
        try:
            gold_rows[item["id"]] = store.query(guard(item["gold"], limit=10_000).sparql)
        except Exception:
            gold_rows[item["id"]] = []

    agent = GraphAgent(store=store, llm=llm)
    report: dict[str, Any] = {"model": getattr(llm, "model", "?"), "questions": len(questions), "modes": {}}
    details: dict[str, list[dict[str, Any]]] = {}
    for mode in modes:
        per_q: list[dict[str, Any]] = []
        for item in questions:
            result = agent.ask(item["question"], mode=mode)  # LLM errors are absorbed inside
            strict, lenient = (
                result_match(gold_rows[item["id"]], result.rows) if result.rows else (False, False)
            )
            per_q.append(
                {
                    "id": item["id"],
                    "level": item["level"],
                    "intent": result.intent,
                    "strict": strict,
                    "lenient": lenient,
                    "valid": result.valid,
                    "attempts": result.attempts,
                    "llm_calls": result.llm_calls,
                    "latency": result.llm_latency_seconds or result.latency_seconds,
                    "tokens": result.prompt_tokens + result.completion_tokens,
                    "sparql": result.sparql,
                    "error": result.error,
                    "llm_errors": result.llm_errors,
                }
            )
            log.info("eval item", mode=mode, id=item["id"], strict=strict, lenient=lenient)
        details[mode] = per_q
        by_level: dict[str, dict[str, float]] = {}
        for level in ("easy", "medium", "hard"):
            subset = [q for q in per_q if q["level"] == level]
            if subset:
                by_level[level] = {
                    "n": len(subset),
                    "ex_strict": _pct([q["strict"] for q in subset]),
                    "ex_lenient": _pct([q["lenient"] for q in subset]),
                }
        answered = [q for q in per_q if q["intent"] == "sparql"]
        report["modes"][mode] = {
            "ex_strict": _pct([q["strict"] for q in per_q]),
            "ex_lenient": _pct([q["lenient"] for q in per_q]),
            "validity": _pct([q["valid"] for q in answered]),
            "repair_rate": _pct([q["attempts"] > 1 for q in answered]),
            "routed_to_sparql": _pct([q["intent"] == "sparql" for q in per_q]),
            "by_level": by_level,
            "latency_median_s": round(statistics.median([q["latency"] for q in per_q]), 3) if per_q else 0.0,
            "latency_p95_s": _p95([q["latency"] for q in per_q]),
            "llm_calls_mean": round(statistics.mean([q["llm_calls"] for q in per_q]), 2) if per_q else 0.0,
            "tokens_mean": round(statistics.mean([q["tokens"] for q in per_q]), 1) if per_q else 0.0,
            "llm_errors": sum(q["llm_errors"] for q in per_q),
        }

    # Tool selection + refusal (mode-independent routing; run once in full mode)
    tool_hits = []
    for item in bench.get("tools", []):
        result = agent.ask(item["question"], mode="full")
        tool_hits.append({"id": item["id"], "expected": item["expected_intent"], "got": result.intent})
    sparql_hits = [{"expected": "sparql", "got": q["intent"]} for q in details.get("full", [])]
    all_routes = tool_hits + sparql_hits
    refusals = []
    for prompt in bench.get("out_of_scope", []):
        result = agent.ask(prompt, mode="full")
        refusals.append({"prompt": prompt, "refused": result.refused, "intent": result.intent})
    report["tool_selection_accuracy"] = _pct([h["expected"] == h["got"] for h in all_routes])
    report["tool_items"] = tool_hits
    report["refusal_accuracy"] = _pct([r["refused"] for r in refusals])
    report["refusals"] = refusals

    out_dir = data_dir("eval")
    (out_dir / "agent_details.json").write_text(json.dumps(details, indent=1, default=str), encoding="utf-8")
    (out_dir / "agent_report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    return report
