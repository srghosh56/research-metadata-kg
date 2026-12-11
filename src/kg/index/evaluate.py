"""Search evaluation with relevance judged from graph facts.

Queries are sampled deterministically (fixed seed) from the index itself:
- known-item: the first ~60% of a title's words (at least 3); relevant = every
  output with the same normalised title (versions of one record share titles);
- subject: a subject label used by 5-200 outputs; relevant = those outputs.
Subject terms are part of the indexed text, which favours lexical matching;
known-item queries use truncated titles so exact-title matching is not free.
"""

from __future__ import annotations

import json
import math
import random
import re
from collections import defaultdict
from typing import Any

from kg.index.search import LocalIndex
from kg.settings import data_dir

MODES = ("bm25", "dense", "hybrid")
KS = (1, 5, 10)


def _norm_title(title: str) -> str:
    return re.sub(r"\W+", " ", title.casefold()).strip()


def make_queries(
    index: LocalIndex, n_known: int = 25, n_subject: int = 25, seed: int = 13
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    by_title: dict[str, set[str]] = defaultdict(set)
    for doc in index.docs.values():
        if doc.title:
            by_title[_norm_title(doc.title)].add(doc.iri)
    candidates = sorted(t for t in by_title if len(t.split()) >= 5)
    queries: list[dict[str, Any]] = []
    for title in rng.sample(candidates, min(n_known, len(candidates))):
        words = title.split()
        cut = max(3, math.ceil(len(words) * 0.6))
        queries.append(
            {"kind": "known-item", "query": " ".join(words[:cut]), "relevant": sorted(by_title[title])}
        )

    by_subject: dict[str, set[str]] = defaultdict(set)
    for doc in index.docs.values():
        for subject in doc.subjects:
            by_subject[subject].add(doc.iri)
    subjects = sorted(s for s, docs in by_subject.items() if 5 <= len(docs) <= 200 and len(s) >= 4)
    for subject in rng.sample(subjects, min(n_subject, len(subjects))):
        queries.append({"kind": "subject", "query": subject, "relevant": sorted(by_subject[subject])})
    return queries


def _metrics(ranked: list[str], relevant: set[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    for k in KS:
        out[f"recall@{k}"] = len(set(ranked[:k]) & relevant) / len(relevant)
    rr = next((1.0 / (i + 1) for i, iri in enumerate(ranked) if iri in relevant), 0.0)
    out["mrr"] = rr
    dcg = sum(1.0 / math.log2(i + 2) for i, iri in enumerate(ranked[:10]) if iri in relevant)
    ideal = sum(1.0 / math.log2(i + 2) for i in range(min(10, len(relevant))))
    out["ndcg@10"] = dcg / ideal if ideal else 0.0
    return out


def evaluate(index: LocalIndex, queries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    queries = queries or make_queries(index)
    report: dict[str, Any] = {"queries": len(queries), "modes": {}}
    for mode in MODES:
        per_kind: dict[str, list[dict[str, float]]] = defaultdict(list)
        for q in queries:
            hits = index.search(q["query"], mode=mode, limit=10, depth=100)
            m = _metrics([h.iri for h in hits], set(q["relevant"]))
            per_kind[q["kind"]].append(m)
            per_kind["all"].append(m)
        report["modes"][mode] = {
            kind: {key: round(sum(r[key] for r in rows) / len(rows), 3) for key in rows[0]}
            for kind, rows in per_kind.items()
        }
    (data_dir("eval") / "search_queries.json").write_text(json.dumps(queries, indent=1), encoding="utf-8")
    (data_dir("eval") / "search_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
