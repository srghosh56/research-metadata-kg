"""LLM judge for faithfulness and free-form correctness, with calibration.

The judge's verdicts on 30 answers are written to docs/labels/graphrag_judge.csv;
once `my_label` is filled, `kg eval labels` reports agreement (accuracy and
Cohen's kappa) so the judge's numbers can be trusted, or not.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from kg.agent.llm import LLM, UsageMeter, extract_json, safe_complete

FAITHFUL_PROMPT = """You check answers for faithfulness.
<context>
{context}
</context>
Question: {question}
Answer: {answer}
Is every factual claim in the answer supported by the context? Claims that the context does not
contain count as unsupported. Reply with JSON: {{"faithful": true|false, "reason": "<one sentence>"}}"""

CORRECT_PROMPT = """You grade answers against reference facts from a knowledge graph.
Reference facts:
{reference}
Question: {question}
Answer: {answer}
Is the answer correct and does it name the key entities from the reference facts? Reply with JSON:
{{"correct": true|false, "reason": "<one sentence>"}}"""


def judge_faithful(llm: LLM, question: str, answer: str, context: str, meter: UsageMeter) -> bool:
    """True when the judge says every claim is supported; endpoint failures count as not faithful."""
    prompt = FAITHFUL_PROMPT.format(context=context[:12000], question=question, answer=answer)
    result = safe_complete(
        llm, [{"role": "user", "content": prompt}], meter, json_mode=True, purpose="judge-faithful"
    )
    return result is not None and bool(extract_json(result.text).get("faithful", False))


def judge_correct(llm: LLM, question: str, answer: str, reference: str, meter: UsageMeter) -> bool:
    """True when the judge says the answer matches the reference facts; failures count as incorrect."""
    prompt = CORRECT_PROMPT.format(reference=reference[:6000], question=question, answer=answer)
    result = safe_complete(
        llm, [{"role": "user", "content": prompt}], meter, json_mode=True, purpose="judge-correct"
    )
    return result is not None and bool(extract_json(result.text).get("correct", False))


def write_calibration(rows: list[dict[str, Any]], path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "system", "kind", "question", "answer", "judge_verdict", "my_label"])
        for r in rows:
            writer.writerow(
                [r["id"], r["system"], r["kind"], r["question"], r["answer"][:1500], int(r["verdict"]), ""]
            )
    return len(rows)


def calibrate_from_labels(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    rows = [
        r for r in csv.DictReader(path.open(encoding="utf-8")) if r.get("my_label", "").strip() in {"0", "1"}
    ]
    if not rows:
        return None
    pairs = [(int(r["judge_verdict"]), int(r["my_label"])) for r in rows]
    n = len(pairs)
    agree = sum(a == b for a, b in pairs) / n
    p_judge = sum(a for a, _ in pairs) / n
    p_human = sum(b for _, b in pairs) / n
    expected = p_judge * p_human + (1 - p_judge) * (1 - p_human)
    kappa = (agree - expected) / (1 - expected) if expected < 1 else 1.0
    return {"labelled": n, "agreement": round(agree, 3), "cohen_kappa": round(kappa, 3)}
