"""Entity-resolution evaluation.

Protocol: take person views that carry an ORCID (ground truth), mask the
ORCID, re-run blocking + both matchers, and score predicted matches against
ORCID agreement. Also measures what blocking saves (pair count with vs
without) and writes the 150 hardest candidate pairs for manual labelling.
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
from pathlib import Path
from typing import Any

from kg.link.matchers import LearnedMatcher, Matcher, RuleMatcher
from kg.link.model import PersonView, all_pairs, build_blocks, candidate_pairs
from kg.logging import get_logger

log = get_logger(__name__)

THRESHOLDS = [0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95]


def mask_orcids(views: dict[str, PersonView]) -> dict[str, PersonView]:
    return {
        iri: dataclasses.replace(
            view,
            orcid=None,
            affiliations=set(view.affiliations),
            coauthors=set(view.coauthors),
            subjects=set(view.subjects),
            years=set(view.years),
            outputs=set(view.outputs),
        )
        for iri, view in views.items()
    }


def prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return round(precision, 3), round(recall, 3), round(f1, 3)


def _in_test_group(orcid: str) -> bool:
    """Deterministic person-level split: half the people train, half test."""
    return int(hashlib.sha256(orcid.encode()).hexdigest()[:8], 16) % 2 == 1


def _threshold_table(
    rows: list[tuple[PersonView, PersonView, float]], gold: dict[tuple[str, str], int]
) -> list[dict[str, Any]]:
    positives = sum(gold[(a.iri, b.iri)] for a, b, _ in rows)
    table = []
    for threshold in THRESHOLDS:
        tp = sum(1 for a, b, s in rows if s >= threshold and gold[(a.iri, b.iri)])
        fp = sum(1 for a, b, s in rows if s >= threshold and not gold[(a.iri, b.iri)])
        fn = positives - tp
        precision, recall, f1 = prf(tp, fp, fn)
        table.append(
            {"threshold": threshold, "tp": tp, "fp": fp, "fn": fn, "p": precision, "r": recall, "f1": f1}
        )
    return table


def evaluate_matchers(views: dict[str, PersonView]) -> dict[str, Any]:
    """Mask ORCIDs on identifier-bearing mentions and score the matchers.

    Protocol: mentions with an ORCID are the ground truth (same ORCID = same
    person). People are split 50/50 by a hash of their ORCID; the learned
    matchers train on candidate pairs within the training half (labels from
    ORCID agreement) and every matcher is scored on pairs within the test half,
    so no test person is seen in training. Results are reported for all test
    pairs and for the harder subset of pairs that do not share an output.
    """
    truthful = {iri: v for iri, v in views.items() if v.orcid}
    if len(truthful) < 4:
        return {"error": "not enough ORCID-bearing views to evaluate", "views": len(views)}

    masked = mask_orcids(truthful)
    pairs = candidate_pairs(build_blocks(masked), require_shared_context=True)

    def label(a: PersonView, b: PersonView) -> int:
        return int(truthful[a.iri].orcid == truthful[b.iri].orcid)

    gold = {(a.iri, b.iri): label(a, b) for a, b in pairs}
    orcid_of = {iri: v.orcid or "" for iri, v in truthful.items()}
    test_pairs = [
        (a, b) for a, b in pairs if _in_test_group(orcid_of[a.iri]) and _in_test_group(orcid_of[b.iri])
    ]
    # Training sees every blocked pair inside the training half (no shared-
    # context filter, as in production training): more, and harder, negatives.
    train_views = {k: v for k, v in masked.items() if not _in_test_group(orcid_of[k])}
    train_pairs = candidate_pairs(build_blocks(train_views), require_shared_context=False)

    # Positives over ALL pairs (not just blocked ones) = blocking's recall ceiling.
    by_orcid: dict[str, int] = {}
    for v in truthful.values():
        by_orcid[v.orcid or ""] = by_orcid.get(v.orcid or "", 0) + 1
    gold_all = sum(n * (n - 1) // 2 for n in by_orcid.values())
    positives_in_blocks = sum(gold.values())

    matchers: dict[str, Matcher] = {"rule": RuleMatcher()}
    train_labels = [label(a, b) for a, b in train_pairs]
    if len(train_pairs) >= 20 and len(set(train_labels)) == 2:
        for kind in ("logreg", "gboost"):
            m = LearnedMatcher(kind)
            m.fit(train_pairs, train_labels)
            matchers[kind] = m

    report: dict[str, Any] = {
        "views_total": len(views),
        "views_with_orcid": len(truthful),
        "distinct_orcids": len(by_orcid),
        "pairs_without_blocking": all_pairs(masked),
        "pairs_with_blocking": len(pairs),
        "blocking_reduction": round(1 - len(pairs) / max(1, all_pairs(masked)), 4),
        "gold_positive_pairs_all": gold_all,
        "gold_positive_pairs_in_blocks": positives_in_blocks,
        "blocking_recall_ceiling": round(positives_in_blocks / gold_all, 3) if gold_all else None,
        "train_pairs": len(train_pairs),
        "train_positives": sum(train_labels),
        "test_pairs": len(test_pairs),
        "test_positives": sum(gold[(a.iri, b.iri)] for a, b in test_pairs),
        "test_pairs_cross_output": sum(1 for a, b in test_pairs if not a.outputs & b.outputs),
        "matchers": {},
        "matchers_cross_output": {},
    }
    # Person-pair level: mention pairs are dominated by people who appear in
    # many versions of one record (one person can contribute thousands of
    # same-person pairs). Keep one deterministic representative pair per
    # unordered (ORCID, ORCID) combination so every person pair counts once.
    representative: dict[tuple[str, str], tuple[PersonView, PersonView]] = {}
    for a, b in sorted(test_pairs, key=lambda p: (p[0].iri, p[1].iri)):
        key = tuple(sorted((orcid_of[a.iri], orcid_of[b.iri])))
        representative.setdefault((key[0], key[1]), (a, b))
    person_pairs = list(representative.values())
    report["person_pairs"] = len(person_pairs)
    report["person_pair_positives"] = sum(gold[(a.iri, b.iri)] for a, b in person_pairs)
    report["matchers_person_pairs"] = {}
    for name, matcher in matchers.items():
        rows = [(a, b, matcher.score(a, b)) for a, b in test_pairs]
        report["matchers"][name] = _threshold_table(rows, gold)
        cross = [(a, b, sc) for a, b, sc in rows if not a.outputs & b.outputs]
        report["matchers_cross_output"][name] = _threshold_table(cross, gold)
        per_person = [(a, b, matcher.score(a, b)) for a, b in person_pairs]
        report["matchers_person_pairs"][name] = _threshold_table(per_person, gold)
    return report


def write_hard_pairs(
    views: dict[str, PersonView], out_path: Path, limit: int = 150, threshold: float = 0.82
) -> int:
    """Candidate pairs WITHOUT identifiers whose rule score is closest to the
    decision threshold — the pairs where a human label is most informative."""
    unidentified = {iri: v for iri, v in views.items() if not v.orcid}
    pairs = candidate_pairs(build_blocks(unidentified), require_shared_context=True)
    rule = RuleMatcher()
    scored = [(a, b, rule.score(a, b)) for a, b in pairs]
    ranked = sorted(scored, key=lambda r: (abs(r[2] - threshold), r[0].iri, r[1].iri))[:limit]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "iri_a",
                "name_a",
                "affiliations_a",
                "iri_b",
                "name_b",
                "affiliations_b",
                "shared_outputs",
                "rule_score",
                "my_label",
            ]
        )
        for a, b, score in ranked:
            writer.writerow(
                [
                    a.iri,
                    a.name,
                    ";".join(sorted(a.affiliations)),
                    b.iri,
                    b.name,
                    ";".join(sorted(b.affiliations)),
                    len(a.outputs & b.outputs),
                    f"{score:.3f}",
                    "",
                ]
            )
    return len(ranked)


def score_labelled_pairs(
    csv_path: Path, views: dict[str, PersonView], threshold: float = 0.82
) -> dict[str, Any] | None:
    """`make eval-labels`: score the rule matcher against the filled my_label column."""
    if not csv_path.exists():
        return None
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    labelled = [r for r in rows if r.get("my_label", "").strip() in {"0", "1"}]
    if not labelled:
        return None
    tp = fp = fn = tn = 0
    for row in labelled:
        gold = row["my_label"].strip() == "1"
        predicted = float(row["rule_score"]) >= threshold
        if predicted and gold:
            tp += 1
        elif predicted and not gold:
            fp += 1
        elif not predicted and gold:
            fn += 1
        else:
            tn += 1
    precision, recall, f1 = prf(tp, fp, fn)
    return {
        "labelled": len(labelled),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "p": precision,
        "r": recall,
        "f1": f1,
    }
