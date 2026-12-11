"""Entity-resolution runner: clusters, sameAs links, curation suggestions."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF

from kg.link.matchers import LearnedMatcher, RuleMatcher, silver_labels
from kg.link.model import (
    PersonView,
    build_blocks,
    candidate_pairs,
    extract_person_views,
    load_mapped_graphs,
)
from kg.logging import current_run_id, get_logger
from kg.ontology.ns import RMKG, SCHEMA
from kg.ops import db
from kg.settings import data_dir, load_config

log = get_logger(__name__)


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def resolve_persons(
    views: dict[str, PersonView], threshold: float | None = None
) -> tuple[list[tuple[str, str, float, str]], dict[str, str]]:
    """Return (matches, cluster assignment). Matches: (iri_a, iri_b, score, method)."""
    cfg = load_config().section("link").get("person", {})
    rule_threshold = threshold if threshold is not None else float(cfg.get("rule_threshold", 0.82))

    matches: list[tuple[str, str, float, str]] = []
    uf = UnionFind()
    for iri in views:
        uf.find(iri)

    # 1. Exact ORCID.
    by_orcid: dict[str, list[str]] = defaultdict(list)
    for iri, view in views.items():
        if view.orcid:
            by_orcid[view.orcid].append(iri)
    for iris in by_orcid.values():
        for other in iris[1:]:
            matches.append((iris[0], other, 1.0, "orcid"))
            uf.union(iris[0], other)

    # 2. Blocked rule matching for views lacking a shared ORCID decision.
    blocks = build_blocks(views)
    rule = RuleMatcher()
    for a, b in candidate_pairs(blocks):
        if a.orcid and b.orcid:
            continue  # ORCID already decided (same or different person)
        score = rule.score(a, b)
        if score >= rule_threshold:
            matches.append((a.iri, b.iri, score, "rule"))
            uf.union(a.iri, b.iri)

    clusters = {iri: uf.find(iri) for iri in views}
    return matches, clusters


def train_classifier(views: dict[str, PersonView], kind: str = "logreg") -> LearnedMatcher | None:
    """Train on silver (ORCID-agreement) labels drawn from *unblocked-context*
    candidate pairs; None when there is not enough signal."""
    pairs = candidate_pairs(build_blocks(views), require_shared_context=False)
    labelled, labels = silver_labels(pairs)
    if len(labelled) < 20 or len(set(labels)) < 2:
        return None
    matcher = LearnedMatcher(kind)
    matcher.fit(labelled, labels)
    return matcher


def write_outputs(
    matches: list[tuple[str, str, float, str]],
    clusters: dict[str, str],
    out_dir: Path | None = None,
    high_threshold: float | None = None,
) -> Path:
    """Persist resolution results at cluster granularity.

    - ORCID matches and rule matches scoring >= the high-confidence threshold
      are certain enough to apply: each member gets one owl:sameAs to its
      cluster's canonical IRI in the linkset (n-1 links per cluster, not n²).
    - Matches between the threshold and the high-confidence threshold would
      merge two *different* high-confidence clusters; each such cluster pair
      becomes one pending curation suggestion for a human.
    """
    cfg = load_config().section("link").get("person", {})
    high = high_threshold if high_threshold is not None else float(cfg.get("high_confidence_threshold", 0.95))
    run_id = current_run_id()

    certain = UnionFind()
    for iri in clusters:
        certain.find(iri)
    for a, b, score, method in matches:
        if method == "orcid" or score >= high:
            certain.union(a, b)

    g = Graph()
    g.bind("owl", OWL)
    g.bind("schema", SCHEMA)
    for member in clusters:
        root = certain.find(member)
        if root != member:
            g.add((URIRef(member), OWL.sameAs, URIRef(root)))
            g.add((URIRef(member), SCHEMA.sameAs, URIRef(root)))
    out = (out_dir or data_dir("linked")) / "sameas.ttl"
    out.write_text(g.serialize(format="turtle"), encoding="utf-8")

    pending: dict[tuple[str, str], float] = {}
    for a, b, score, method in matches:
        if method == "orcid" or score >= high:
            continue
        ra, rb = sorted((certain.find(a), certain.find(b)))
        if ra != rb:
            pending[(ra, rb)] = max(score, pending.get((ra, rb), 0.0))

    db.init_db()
    with db.session_scope() as session:
        session.query(db.EntityCluster).filter_by(entity_type="person").delete()
        for member, root in clusters.items():
            method = (
                "orcid"
                if "/orcid/" in certain.find(member)
                else ("rule-certain" if certain.find(member) != member else "single")
            )
            session.add(
                db.EntityCluster(
                    run_id=run_id,
                    entity_type="person",
                    cluster_key=root,
                    member_iri=member,
                    method=method,
                )
            )
        # Pending link suggestions are regenerated each run; human decisions
        # (accepted / rejected) are kept and never re-proposed.
        session.query(db.CurationSuggestion).filter_by(origin="link", status="pending").delete()
        decided = {
            (row.subject_iri, (row.payload or {}).get("object_iri"))
            for row in session.query(db.CurationSuggestion).filter_by(kind="same_as").all()
        }
        for (a, b), score in sorted(pending.items()):
            if (a, b) in decided:
                continue
            session.add(
                db.CurationSuggestion(
                    kind="same_as",
                    origin="link",
                    subject_iri=a,
                    payload={"object_iri": b, "method": "rule"},
                    confidence=round(score, 4),
                )
            )
    return out


def run_link(mapped_dir: Path | None = None) -> dict[str, int]:
    graphs = load_mapped_graphs(mapped_dir or data_dir("mapped"))
    views = extract_person_views(graphs)
    matches, clusters = resolve_persons(views)
    write_outputs(matches, clusters)
    org_links = link_organisations(graphs)
    n_clusters = len(set(clusters.values()))
    stats = {
        "person_views": len(views),
        "pair_matches": len(matches),
        "clusters": n_clusters,
        "org_sameas": org_links,
    }
    log.info("link done", stats=stats)
    return stats


def link_organisations(graphs: list[Graph]) -> int:
    """ROR-identified organisations get owl:sameAs links to ror.org (and the
    Wikidata bridge when the authority cache knows it)."""
    g_out = Graph()
    g_out.bind("owl", OWL)
    seen: set[str] = set()
    for g in graphs:
        for org in g.subjects(RDF.type, RMKG.Organization):
            ror = g.value(org, RMKG.ror)
            if ror and str(org) not in seen:
                seen.add(str(org))
                g_out.add((org, OWL.sameAs, URIRef(f"https://ror.org/{ror}")))
                g_out.add((org, RMKG.ror, Literal(str(ror))))
    out = data_dir("linked") / "org_sameas.ttl"
    out.write_text(g_out.serialize(format="turtle"), encoding="utf-8")
    return len(seen)
