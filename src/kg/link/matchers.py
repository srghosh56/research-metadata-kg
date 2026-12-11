"""Two person matchers: a weighted rule score and learned classifiers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from rapidfuzz import fuzz

from kg.link.model import PersonView, normalise_text

FEATURE_NAMES = [
    "name_token_sort",
    "name_partial",
    "family_exact",
    "given_initial_match",
    "affiliation_jaccard",
    "coauthor_jaccard",
    "subject_jaccard",
    "year_proximity",
    "shared_output",
]


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def features(a: PersonView, b: PersonView) -> list[float]:
    name_a, name_b = normalise_text(a.name), normalise_text(b.name)
    family_a, family_b = normalise_text(a.family), normalise_text(b.family)
    given_a, given_b = normalise_text(a.given), normalise_text(b.given)
    year_gap = min((abs(x - y) for x in a.years for y in b.years), default=10)
    return [
        fuzz.token_sort_ratio(name_a, name_b) / 100.0,
        fuzz.partial_ratio(name_a, name_b) / 100.0,
        1.0 if family_a and family_a == family_b else 0.0,
        1.0 if given_a[:1] and given_a[:1] == given_b[:1] else 0.0,
        _jaccard(a.affiliations, b.affiliations),
        _jaccard(a.coauthors, b.coauthors),
        _jaccard(a.subjects, b.subjects),
        max(0.0, 1.0 - year_gap / 10.0),
        # the same name on the same output, seen through two sources, is the
        # strongest evidence that two un-identified mentions are one person
        1.0 if a.outputs & b.outputs else 0.0,
    ]


class Matcher(Protocol):
    def score(self, a: PersonView, b: PersonView) -> float: ...


@dataclass
class RuleMatcher:
    """Transparent weighted sum; the threshold comes from config.yaml and is
    chosen from the precision/recall-by-threshold evaluation."""

    # The first eight weights sum to 1; shared_output is a bonus on top, and
    # the total is capped at 1.
    weights: tuple[float, ...] = (0.30, 0.10, 0.15, 0.05, 0.20, 0.10, 0.05, 0.05, 0.15)

    def score(self, a: PersonView, b: PersonView) -> float:
        total = sum(w * f for w, f in zip(self.weights, features(a, b), strict=True))
        return float(min(1.0, total))


class LearnedMatcher:
    """scikit-learn classifier over the same features, trained on silver labels
    (pairs that share an ORCID = positive, different ORCIDs = negative)."""

    def __init__(self, kind: str = "logreg") -> None:
        from sklearn.ensemble import GradientBoostingClassifier
        from sklearn.linear_model import LogisticRegression

        self.kind = kind
        self.model: Any = (
            LogisticRegression(max_iter=1000)
            if kind == "logreg"
            else GradientBoostingClassifier(random_state=0)
        )
        self.fitted = False

    def fit(self, pairs: list[tuple[PersonView, PersonView]], labels: list[int]) -> None:
        x = [features(a, b) for a, b in pairs]
        self.model.fit(x, labels)
        self.fitted = True

    def score(self, a: PersonView, b: PersonView) -> float:
        proba = self.model.predict_proba([features(a, b)])[0]
        return float(proba[1])


def silver_labels(
    pairs: list[tuple[PersonView, PersonView]],
) -> tuple[list[tuple[PersonView, PersonView]], list[int]]:
    """Label candidate pairs using ORCID agreement; pairs lacking ORCID on
    either side are unusable for training and skipped."""
    labelled, labels = [], []
    for a, b in pairs:
        if a.orcid and b.orcid:
            labelled.append((a, b))
            labels.append(1 if a.orcid == b.orcid else 0)
    return labelled, labels
