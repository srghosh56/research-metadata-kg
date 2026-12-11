"""Evaluation of subject enrichment, and suggestion generation.

Protocol: records with good subjects are split 80/20 by a hash of their
normalised title (versions of one record share a title and subjects, so a
random split would leak near-duplicates into the test set). The classifier
trains on the 80%; on held-out records the subjects are hidden and each
approach is scored with precision@k and recall@k. The LLM approaches run on a
fixed-size sample of the held-out set (every call is cached).
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from kg.agent.llm import LLM, UsageMeter
from kg.enrich.subjects import (
    Prediction,
    SubjectClassifier,
    good_and_weak,
    label_space,
    llm_choose,
    llm_verify,
    suggestions_payload,
)
from kg.index.documents import SearchDoc
from kg.logging import get_logger
from kg.ontology import ns
from kg.ops import db
from kg.settings import PROJECT_ROOT, data_dir

log = get_logger(__name__)
LABELS_CSV = PROJECT_ROOT / "docs" / "labels" / "enrichment.csv"
KS = (1, 3)


def _is_test(doc: SearchDoc) -> bool:
    key = re.sub(r"\W+", " ", doc.title.casefold()).strip()
    return int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % 5 == 0


def _score(preds: list[Prediction], gold: set[str]) -> dict[str, float]:
    iris = [p.concept_iri for p in preds]
    out: dict[str, float] = {}
    for k in KS:
        hits = len(set(iris[:k]) & gold)
        out[f"p@{k}"] = hits / k
        out[f"r@{k}"] = hits / len(gold) if gold else 0.0
    out["emitted"] = float(len(iris))
    out["precision_emitted"] = (len(set(iris) & gold) / len(iris)) if iris else 0.0
    return out


def _mean(rows: list[dict[str, float]]) -> dict[str, float]:
    return {key: round(sum(r[key] for r in rows) / len(rows), 3) for key in rows[0]} if rows else {}


def evaluate(docs: list[SearchDoc], llm: LLM | None, llm_sample: int = 100) -> dict[str, Any]:
    labels = label_space(docs)
    good, weak = good_and_weak(docs, labels)
    train = [d for d in good if not _is_test(d)]
    test = [d for d in good if _is_test(d)]
    clf = SubjectClassifier(labels).fit(train)
    space = set(labels)

    def gold(doc: SearchDoc) -> set[str]:
        return {ns.subject_iri(None, s) for s in doc.subjects if s in space}

    results: dict[str, list[dict[str, float]]] = {"classifier": [], "llm": [], "hybrid": []}
    sample = sorted(test, key=lambda d: hashlib.sha256(d.iri.encode()).hexdigest())[:llm_sample]
    sample_ids = {d.iri for d in sample}
    meter = UsageMeter()
    classifier_on_sample: list[dict[str, float]] = []
    for doc in test:
        preds = clf.predict(doc, k=5)
        row = _score(preds, gold(doc))
        results["classifier"].append(row)
        if doc.iri in sample_ids:
            classifier_on_sample.append(row)
            if llm is not None:
                results["llm"].append(_score(llm_choose(llm, doc, clf.candidates(doc), meter), gold(doc)))
                results["hybrid"].append(_score(llm_verify(llm, doc, preds, meter), gold(doc)))
    report: dict[str, Any] = {
        "labels": len(labels),
        "good_records": len(good),
        "weak_records": len(weak),
        "train": len(train),
        "test": len(test),
        "llm_sample": len(sample),
        "model": getattr(llm, "model", None),
        "classifier_all_test": _mean(results["classifier"]),
        "classifier_on_sample": _mean(classifier_on_sample),
        "llm_on_sample": _mean(results["llm"]),
        "hybrid_on_sample": _mean(results["hybrid"]),
        "llm_calls": meter.calls,
        "llm_cached_calls": meter.cached_calls,
    }
    (data_dir("eval") / "enrichment_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def propose(docs: list[SearchDoc], llm: LLM, limit: int = 100) -> int:
    """Hybrid enrichment for weak records → pending curation suggestions and
    docs/labels/enrichment.csv (empty `my_label` column for review)."""
    labels = label_space(docs)
    good, weak = good_and_weak(docs, labels)
    clf = SubjectClassifier(labels).fit(good)
    meter = UsageMeter()
    weak = sorted(weak, key=lambda d: hashlib.sha256(d.iri.encode()).hexdigest())
    rows: list[list[Any]] = []
    db.init_db()
    with db.session_scope() as session:
        session.query(db.CurationSuggestion).filter_by(origin="enrich", status="pending").delete()
        for doc in weak:
            if len(rows) >= limit:
                break
            kept = llm_verify(llm, doc, clf.predict(doc, k=5), meter)
            for pred in kept[:2]:
                if len(rows) >= limit:
                    break
                session.add(
                    db.CurationSuggestion(
                        kind="subject",
                        origin="enrich",
                        subject_iri=doc.iri,
                        payload=suggestions_payload(doc, pred),
                        confidence=round(pred.score, 4),
                    )
                )
                rows.append(
                    [
                        doc.iri,
                        doc.title[:150],
                        pred.label,
                        pred.concept_iri,
                        f"{pred.score:.3f}",
                        pred.evidence or "",
                        "",
                    ]
                )
    LABELS_CSV.parent.mkdir(parents=True, exist_ok=True)
    with LABELS_CSV.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["record_iri", "title", "suggested_subject", "concept_iri", "score", "evidence", "my_label"]
        )
        writer.writerows(rows)
    return len(rows)


def score_enrichment_labels(csv_path: Path) -> dict[str, Any] | None:
    """`make eval-labels`: precision of the suggestions you marked 1/0."""
    if not csv_path.exists():
        return None
    rows = [
        r
        for r in csv.DictReader(csv_path.open(encoding="utf-8"))
        if r.get("my_label", "").strip() in {"0", "1"}
    ]
    if not rows:
        return None
    correct = sum(r["my_label"].strip() == "1" for r in rows)
    return {"labelled": len(rows), "correct": correct, "precision": round(correct / len(rows), 3)}
