"""GraphRAG vs vector RAG vs hybrid on templated and free-form questions."""

from __future__ import annotations

import json
import statistics
from typing import Any

from kg.agent.llm import LLM, UsageMeter
from kg.graphrag.judge import judge_correct, judge_faithful, write_calibration
from kg.graphrag.questions import FREE_FORM, cached_questions
from kg.graphrag.systems import Systems
from kg.index.search import LocalIndex
from kg.load.store import GraphStore
from kg.logging import get_logger
from kg.settings import PROJECT_ROOT, data_dir

log = get_logger(__name__)
SYSTEMS = ("vector", "graph", "hybrid")
CALIBRATION_CSV = PROJECT_ROOT / "docs" / "labels" / "graphrag_judge.csv"


def name_recall(answer: str, gold: list[str], top: int) -> float:
    text = answer.casefold()
    hits = sum(1 for g in gold if g.casefold() in text)
    return min(1.0, hits / max(1, min(top, len(gold))))


def evaluate(
    store: GraphStore,
    index: LocalIndex,
    llm: LLM,
    limit: int | None = None,
    free_form: bool = True,
    held_out: bool = False,
) -> dict[str, Any]:
    """`held_out` scores new questions, disjoint from the set retrieval was developed on.
    It writes its own report and leaves the label file alone."""
    systems = Systems(store, index, llm)
    questions = cached_questions(store, data_dir("eval") / "graphrag_questions.json")
    suffix = ""
    if held_out:
        seen = frozenset(q.question for q in questions)
        questions = cached_questions(
            store, data_dir("eval") / "graphrag_questions_heldout.json", seen_questions=seen
        )
        suffix, free_form = "_heldout", False
    if limit:
        questions = questions[:limit]
    meter = UsageMeter()
    details: list[dict[str, Any]] = []
    calibration: list[dict[str, Any]] = []
    for q in questions:
        for name in SYSTEMS:
            ans = systems.answer(name, q.question)
            cited_in_context = [c for c in ans.citations if c in ans.context_iris]
            cited_gold = [c for c in ans.citations if c in set(q.evidence)]
            faithful = judge_faithful(llm, q.question, ans.text, ans.context_text, meter)
            details.append(
                {
                    "id": q.id,
                    "template": q.template,
                    "system": name,
                    "correctness": name_recall(ans.text, q.gold, q.top),
                    "citations": len(ans.citations),
                    "citation_precision_context": len(cited_in_context) / len(ans.citations)
                    if ans.citations
                    else None,
                    "citation_precision_gold": len(cited_gold) / len(ans.citations)
                    if ans.citations
                    else None,
                    "gold_in_context": sum(1 for e in q.evidence if e in ans.context_iris)
                    / max(1, len(q.evidence)),
                    "faithful": faithful,
                    "latency": ans.latency_seconds,
                    "tokens": ans.prompt_tokens + ans.completion_tokens,
                }
            )
            if len(calibration) < 15 and name in ("graph", "vector") and q.id.endswith(("00", "05")):
                calibration.append(
                    {
                        "id": q.id,
                        "system": name,
                        "kind": "faithfulness",
                        "question": q.question,
                        "answer": ans.text,
                        "verdict": faithful,
                    }
                )
    free: list[dict[str, Any]] = []
    if free_form:
        for i, question in enumerate(FREE_FORM):
            for name in SYSTEMS:
                ans = systems.answer(name, question)
                # reference facts for the judge: the GraphRAG context (graph facts) for the question
                reference = systems.context("graph", question).render(max_passages=8, max_triples=80)
                correct = judge_correct(llm, question, ans.text, reference, meter)
                free.append(
                    {"id": f"ff-{i:02d}", "system": name, "correct": correct, "latency": ans.latency_seconds}
                )
                if len(calibration) < 30 and name != "hybrid":
                    calibration.append(
                        {
                            "id": f"ff-{i:02d}",
                            "system": name,
                            "kind": "correctness",
                            "question": question,
                            "answer": ans.text,
                            "verdict": correct,
                        }
                    )

    def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
        def mean(key: str) -> float | None:
            vals = [r[key] for r in rows if r.get(key) is not None]
            return round(statistics.mean(vals), 3) if vals else None

        return {
            "n": len(rows),
            "correctness": mean("correctness"),
            "gold_in_context": mean("gold_in_context"),
            "citation_precision_context": mean("citation_precision_context"),
            "citation_precision_gold": mean("citation_precision_gold"),
            "faithful_rate": round(sum(r["faithful"] for r in rows) / len(rows), 3) if rows else None,
            "latency_median_s": round(statistics.median(r["latency"] for r in rows), 2) if rows else None,
            "tokens_mean": mean("tokens"),
        }

    report: dict[str, Any] = {
        "model": getattr(llm, "model", None),
        "templated_questions": len(questions),
        "by_system": {s: summary([d for d in details if d["system"] == s]) for s in SYSTEMS},
        "by_template": {
            t: {s: summary([d for d in details if d["system"] == s and d["template"] == t]) for s in SYSTEMS}
            for t in sorted({d["template"] for d in details})
        },
        "free_form": {
            s: round(
                sum(r["correct"] for r in free if r["system"] == s)
                / max(1, sum(r["system"] == s for r in free)),
                3,
            )
            for s in SYSTEMS
        }
        if free
        else {},
        "judge_calls": meter.calls,
        "llm_errors": meter.errors + systems.meter.errors,
        "calibration_rows": 0 if held_out else write_calibration(calibration, CALIBRATION_CSV),
    }
    (data_dir("eval") / f"graphrag_details{suffix}.json").write_text(
        json.dumps(details + free, indent=1), encoding="utf-8"
    )
    (data_dir("eval") / f"graphrag_report{suffix}.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    return report
