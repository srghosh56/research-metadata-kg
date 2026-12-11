"""Entity-resolution tests: blocking, matchers, clustering, evaluation."""

from __future__ import annotations

import dataclasses
import random

from rdflib import Graph

from kg.link.evaluate import evaluate_matchers, mask_orcids, write_hard_pairs
from kg.link.matchers import LearnedMatcher, RuleMatcher, features, silver_labels
from kg.link.model import (
    PersonView,
    all_pairs,
    build_blocks,
    candidate_pairs,
    extract_person_views,
)
from kg.link.run import UnionFind, resolve_persons
from kg.logging import new_run_id


def _view(
    iri: str,
    name: str,
    orcid: str | None = None,
    affiliations: set[str] | None = None,
    coauthors: set[str] | None = None,
    subjects: set[str] | None = None,
    years: set[int] | None = None,
) -> PersonView:
    given, _, family = name.partition(" ")
    return PersonView(
        iri=iri,
        name=name,
        given=given,
        family=family,
        orcid=orcid,
        affiliations=affiliations or set(),
        coauthors=coauthors or set(),
        subjects=subjects or set(),
        years=years or {2024},
        outputs={iri + "/out"},
    )


def test_extract_person_views_merges_mentions() -> None:
    ttl = """
    @prefix rmkg: <https://w3id.org/rmkg/ontology#> .
    <urn:o1> rmkg:creator <urn:p1> , <urn:p2> ;
             rmkg:about <urn:s1> ;
             rmkg:publicationYear "2024" .
    <urn:p1> rmkg:name "Maria Garcia" ; rmkg:orcid "0000-0002-1825-0097" ;
             rmkg:affiliation <urn:org1> .
    <urn:p2> rmkg:name "Wei Chen" .
    <urn:org1> rmkg:name "Marine Institute" ; rmkg:ror "04rrcya72" .
    """
    views = extract_person_views([Graph().parse(data=ttl, format="turtle")])
    assert len(views) == 2
    garcia = views["urn:p1"]
    assert garcia.orcid == "0000-0002-1825-0097"
    assert "04rrcya72" in garcia.affiliations
    assert "wei chen" in garcia.coauthors
    assert 2024 in garcia.years


def test_blocking_reduces_pairs_but_keeps_same_person() -> None:
    a = _view("urn:a", "Maria Garcia", affiliations={"marine institute"})
    b = _view("urn:b", "Maria Garcia", affiliations={"marine institute"})
    c = _view("urn:c", "Zoltan Varga", affiliations={"other place"})
    views = {v.iri: v for v in (a, b, c)}
    blocks = build_blocks(views)
    pairs = candidate_pairs(blocks)
    assert (a, b) in pairs or (b, a) in pairs
    assert len(pairs) == 1  # c never compared
    assert all_pairs(views) == 3


def test_rule_matcher_scores_same_person_higher() -> None:
    rule = RuleMatcher()
    same_a = _view("urn:a", "Maria Garcia", affiliations={"marine institute"}, coauthors={"wei chen"})
    same_b = _view("urn:b", "M Garcia", affiliations={"marine institute"}, coauthors={"wei chen"})
    other = _view("urn:c", "Mario Garcia", affiliations={"different university"})
    assert rule.score(same_a, same_b) > rule.score(same_a, other)
    assert rule.score(same_a, same_b) >= 0.8


def test_resolve_persons_orcid_and_rule_clusters() -> None:
    new_run_id()
    views = {
        v.iri: v
        for v in (
            _view("urn:a", "Maria Garcia", orcid="0000-0002-1825-0097"),
            _view("urn:b", "M Garcia", orcid="0000-0002-1825-0097"),
            _view("urn:c", "Wei Chen", affiliations={"marine institute"}, coauthors={"maria garcia"}),
            _view("urn:d", "Wei Chen", affiliations={"marine institute"}, coauthors={"maria garcia"}),
            _view("urn:e", "Ana Smith"),
        )
    }
    matches, clusters = resolve_persons(views)
    methods = {m[3] for m in matches}
    assert "orcid" in methods and "rule" in methods
    assert clusters["urn:a"] == clusters["urn:b"]
    assert clusters["urn:c"] == clusters["urn:d"]
    assert clusters["urn:e"] not in (clusters["urn:a"], clusters["urn:c"])


def test_union_find_path_compression() -> None:
    uf = UnionFind()
    uf.union("a", "b")
    uf.union("b", "c")
    assert uf.find("c") == uf.find("a")


def _synthetic_world(n_people: int = 60, mentions_each: int = 3) -> dict[str, PersonView]:
    """Synthetic mention set with name noise for evaluation tests."""
    rng = random.Random(7)
    firsts = ["Maria", "Wei", "Ana", "John", "Priya", "Lena", "Omar", "Ivan", "Sara", "Tom"]
    lasts = ["Garcia", "Chen", "Smith", "Kumar", "Novak", "Haddad", "Silva", "Mori", "Weber", "Rossi"]
    orgs = ["marine institute", "coastal university", "polar lab"]
    views: dict[str, PersonView] = {}
    for i in range(n_people):
        # 20 name combinations for 60 people: realistic same-name collisions
        first, last = firsts[i % 4], lasts[i % 5]
        orcid = f"0000-0002-{1000 + i:04d}-{i % 10}00{i % 7}"
        org = orgs[i % 3]
        for m in range(mentions_each):
            name = f"{first} {last}" if m == 0 else (f"{first[0]} {last}" if m == 1 else f"{last}, {first}")
            iri = f"urn:p{i}m{m}"
            views[iri] = _view(
                iri,
                name,
                orcid=orcid,
                affiliations={org},
                coauthors={f"co{i % 5}"},
                subjects={f"s{i % 4}"},
                years={2020 + (i + m) % 5},
            )
    _ = rng
    return views


def test_evaluation_masks_orcids_and_reports_metrics(tmp_path) -> None:  # type: ignore[no-untyped-def]
    views = _synthetic_world()
    report = evaluate_matchers(views)
    assert report["views_with_orcid"] == len(views)
    assert report["pairs_with_blocking"] < report["pairs_without_blocking"]
    assert 0 < report["blocking_reduction"] <= 1
    rule_rows = report["matchers"]["rule"]
    best_f1 = max(r["f1"] for r in rule_rows)
    assert best_f1 > 0.6  # sanity: the rule matcher works on clean synthetic data
    assert "logreg" in report["matchers"] and "gboost" in report["matchers"]

    assert report["test_pairs"] > 0 and report["train_pairs"] > 0
    out = tmp_path / "pairs.csv"
    unlabelled = {k: dataclasses.replace(v, orcid=None) for k, v in views.items()}
    n = write_hard_pairs(unlabelled, out, limit=20)
    assert n == 20
    header = out.read_text().splitlines()[0]
    assert "my_label" in header


def test_mask_orcids_is_pure() -> None:
    views = {"urn:a": _view("urn:a", "Maria Garcia", orcid="0000-0002-1825-0097")}
    masked = mask_orcids(views)
    assert masked["urn:a"].orcid is None
    assert views["urn:a"].orcid is not None


def test_learned_matcher_trains_on_silver_labels() -> None:
    views = _synthetic_world()
    pairs = candidate_pairs(build_blocks(views), require_shared_context=False)
    labelled, labels = silver_labels(pairs)
    assert len(labelled) >= 20 and 0 in labels and 1 in labels
    m = LearnedMatcher("logreg")
    m.fit(labelled, labels)
    pos = next((a, b) for (a, b), y in zip(labelled, labels, strict=True) if y == 1)
    neg = next((a, b) for (a, b), y in zip(labelled, labels, strict=True) if y == 0)
    assert m.score(*pos) > m.score(*neg)
    assert len(features(*pos)) == 9


def test_write_outputs_two_tiers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from rdflib import Graph
    from rdflib.namespace import OWL

    from kg.link.run import write_outputs
    from kg.ops import db
    from kg.ops.curation import list_suggestions

    new_run_id()
    matches = [
        ("urn:a", "urn:b", 0.97, "rule"),  # certain -> linkset
        ("urn:b", "urn:c", 0.97, "rule"),  # certain -> linkset
        ("urn:c", "urn:d", 0.85, "rule"),  # between thresholds -> one suggestion
        ("urn:a", "urn:d", 0.83, "rule"),  # same cluster pair -> merged into that suggestion
    ]
    clusters = dict.fromkeys(("urn:a", "urn:b", "urn:c", "urn:d"), "urn:a") | {"urn:e": "urn:e"}
    out = write_outputs(matches, clusters, out_dir=tmp_path, high_threshold=0.95)
    g = Graph().parse(out, format="turtle")
    assert len(list(g.triples((None, OWL.sameAs, None)))) == 2  # b,c -> a
    pending = list_suggestions()
    assert len(pending) == 1 and pending[0]["confidence"] == 0.85
    # re-run is idempotent: still one pending suggestion
    write_outputs(matches, clusters, out_dir=tmp_path, high_threshold=0.95)
    assert len(list_suggestions()) == 1
    with db.session_scope() as session:
        assert session.query(db.EntityCluster).count() == 5


def test_blocking_tolerates_swapped_name_order() -> None:
    a = PersonView(
        iri="urn:a", name="Thanasis Vergoulis", given="Thanasis", family="Vergoulis", affiliations={"athena"}
    )
    b = PersonView(
        iri="urn:b", name="Vergoulis Thanasis", given="Vergoulis", family="Thanasis", affiliations={"athena"}
    )
    pairs = candidate_pairs(build_blocks({"urn:a": a, "urn:b": b}))
    assert len(pairs) == 1  # found once, although the pair shares two blocks
