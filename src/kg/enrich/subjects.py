"""Subject enrichment for records with weak subjects.

Label space: subject concepts used by at least `min_support` outputs (the
SKOS concepts the crosswalks mint from source keywords). Three approaches:

(a) classifier — TF-IDF over title + description, one-vs-rest logistic
    regression, ranked by probability;
(b) llm — candidates retrieved by TF-IDF similarity between the record and
    each concept's training centroid; the LLM picks concepts from that list
    only, as JSON validated with Pydantic (IRI from the list, confidence,
    evidence span copied from the text);
(c) hybrid — the classifier proposes its top candidates and the LLM verifies
    each one, with the same validation.

Outputs are validated (IRI in the offered list, evidence span literally in the
text) and turned into curation suggestions; nothing is written to the graph.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

import numpy as np
from pydantic import BaseModel, Field, ValidationError

from kg.agent.llm import LLM, UsageMeter, extract_json, safe_complete
from kg.index.documents import SearchDoc
from kg.logging import get_logger
from kg.ontology import ns

log = get_logger(__name__)


def record_text(doc: SearchDoc) -> str:
    return f"{doc.title}\n{doc.description[:1500]}".strip()


@dataclass
class Prediction:
    concept_iri: str
    label: str
    score: float
    evidence: str | None = None
    method: str = ""


class LLMChoice(BaseModel):
    concept_iri: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: str = Field(min_length=3, max_length=300)


class LLMChoices(BaseModel):
    subjects: list[LLMChoice] = Field(default_factory=list, max_length=5)


class LLMVerdict(BaseModel):
    concept_iri: str
    keep: bool
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: str = Field(default="", max_length=300)


class LLMVerdicts(BaseModel):
    verdicts: list[LLMVerdict] = Field(default_factory=list)


def label_space(docs: list[SearchDoc], min_support: int = 20, max_labels: int = 60) -> list[str]:
    counts = Counter(s for d in docs for s in set(d.subjects))
    return [label for label, n in counts.most_common(max_labels) if n >= min_support]


def good_and_weak(docs: list[SearchDoc], labels: list[str]) -> tuple[list[SearchDoc], list[SearchDoc]]:
    """Good: >=1 subject inside the label space and a non-trivial text.
    Weak: no subject at all (the records enrichment is for)."""
    space = set(labels)
    good = [d for d in docs if set(d.subjects) & space and len(record_text(d)) >= 40]
    weak = [d for d in docs if not d.subjects and len(record_text(d)) >= 40]
    return good, weak


class SubjectClassifier:
    """(a) TF-IDF + one-vs-rest logistic regression (multi-label)."""

    def __init__(self, labels: list[str]) -> None:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.multiclass import OneVsRestClassifier
        from sklearn.preprocessing import MultiLabelBinarizer

        if len(labels) < 2:
            raise ValueError(
                "not enough subject data: at least two subjects must each be used by 20 or more records "
                "(the fixture slice is too small; harvest a larger one)"
            )
        self.labels = labels
        self.vectorizer = TfidfVectorizer(
            sublinear_tf=True, min_df=2, max_features=50_000, ngram_range=(1, 2)
        )
        self.binarizer = MultiLabelBinarizer(classes=labels)
        self.model = OneVsRestClassifier(LogisticRegression(max_iter=1000, C=4.0, class_weight="balanced"))
        self.centroids: np.ndarray[Any, Any] | None = None

    def fit(self, docs: list[SearchDoc]) -> SubjectClassifier:
        x = self.vectorizer.fit_transform([record_text(d) for d in docs])
        y = self.binarizer.fit_transform([[s for s in d.subjects if s in self.labels] for d in docs])
        self.model.fit(x, y)
        # per-concept TF-IDF centroids for candidate retrieval in (b)
        centroids = []
        width = x.shape[1]
        for j in range(len(self.labels)):
            rows = x[np.asarray(y[:, j]).ravel() == 1]
            if rows.shape[0] == 0:
                # a label with no training record after the split: zero centroid, never a candidate
                centroids.append(np.zeros(width))
                continue
            centroid = np.asarray(rows.mean(axis=0)).ravel()
            norm = np.linalg.norm(centroid)
            centroids.append(centroid / norm if norm else centroid)
        self.centroids = np.vstack(centroids)
        return self

    def predict(self, doc: SearchDoc, k: int = 5) -> list[Prediction]:
        proba = self.model.predict_proba(self.vectorizer.transform([record_text(doc)]))[0]
        order = np.argsort(-proba)[:k]
        return [
            Prediction(
                ns.subject_iri(None, self.labels[i]), self.labels[i], float(proba[i]), method="classifier"
            )
            for i in order
        ]

    def candidates(self, doc: SearchDoc, k: int = 15) -> list[tuple[str, str]]:
        """Concept (iri, label) pairs most similar to the record's text."""
        assert self.centroids is not None
        vec = self.vectorizer.transform([record_text(doc)]).toarray().ravel()
        # numpy 2.x with Apple Accelerate raises spurious floating-point flags in
        # matmul on finite inputs; results were verified against plain dot products.
        with np.errstate(all="ignore"):
            sims = self.centroids @ vec
        order = np.argsort(-sims)[:k]
        return [(ns.subject_iri(None, self.labels[i]), self.labels[i]) for i in order]


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold()).strip()


def _evidence_ok(evidence: str, text: str) -> bool:
    """The evidence span must literally occur in the record (whitespace/case-insensitive)."""
    span = _squash(evidence)
    return len(span) >= 3 and span in _squash(text)


def llm_choose(
    llm: LLM, doc: SearchDoc, candidates: list[tuple[str, str]], meter: UsageMeter
) -> list[Prediction]:
    """(b) LLM picks from the candidate list only; invalid choices are dropped."""
    text = record_text(doc)
    listing = "\n".join(f"- {iri} : {label}" for iri, label in candidates)
    prompt = (
        "Choose the subjects that describe this research output, ONLY from the candidate list.\n"
        f"Record:\n<record>\n{text}\n</record>\n"
        f"Candidates (IRI : label):\n{listing}\n"
        'Return JSON: {"subjects": [{"concept_iri": "<IRI from the list>", "confidence": 0.0-1.0, '
        '"evidence": "<a short phrase copied exactly from the record>"}]} with at most 3 subjects, '
        "or an empty list if none fit."
    )
    result = safe_complete(
        llm, [{"role": "user", "content": prompt}], meter, json_mode=True, purpose="enrich-choose"
    )
    if result is None:
        return []
    allowed = dict(candidates)
    try:
        parsed = LLMChoices.model_validate(extract_json(result.text))
    except ValidationError:
        return []
    out = []
    for choice in parsed.subjects:
        if choice.concept_iri in allowed and _evidence_ok(choice.evidence, text):
            out.append(
                Prediction(
                    choice.concept_iri, allowed[choice.concept_iri], choice.confidence, choice.evidence, "llm"
                )
            )
    return sorted(out, key=lambda p: -p.score)


def llm_verify(llm: LLM, doc: SearchDoc, proposals: list[Prediction], meter: UsageMeter) -> list[Prediction]:
    """(c) LLM verifies the classifier's proposals; keeps only supported ones."""
    text = record_text(doc)
    listing = "\n".join(f"- {p.concept_iri} : {p.label}" for p in proposals)
    prompt = (
        "A classifier proposed these subjects for a research output. For each, decide whether the record "
        "supports it.\n"
        f"Record:\n<record>\n{text}\n</record>\n"
        f"Proposals (IRI : label):\n{listing}\n"
        'Return JSON: {"verdicts": [{"concept_iri": "<IRI>", "keep": true|false, '
        '"confidence": 0.0-1.0, "evidence": "<phrase copied exactly from the record, if keep>"}]}'
    )
    result = safe_complete(
        llm, [{"role": "user", "content": prompt}], meter, json_mode=True, purpose="enrich-verify"
    )
    if result is None:
        return []
    by_iri = {p.concept_iri: p for p in proposals}
    try:
        parsed = LLMVerdicts.model_validate(extract_json(result.text))
    except ValidationError:
        return []
    out = []
    for verdict in parsed.verdicts:
        base = by_iri.get(verdict.concept_iri)
        if base and verdict.keep and _evidence_ok(verdict.evidence, text):
            # rank by the classifier's probability, tie-broken by the verifier
            out.append(Prediction(base.concept_iri, base.label, base.score, verdict.evidence, "hybrid"))
    return sorted(out, key=lambda p: -p.score)


def suggestions_payload(doc: SearchDoc, pred: Prediction) -> dict[str, Any]:
    return {
        "concept_iri": pred.concept_iri,
        "label": pred.label,
        "method": pred.method,
        "evidence": pred.evidence,
        "record_title": doc.title[:200],
    }


def dumps(preds: list[Prediction]) -> str:
    return json.dumps([p.__dict__ for p in preds])
