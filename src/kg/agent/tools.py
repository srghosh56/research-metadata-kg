"""Agent tools. Read tools never write; the single action tool only creates a
*pending* curation suggestion that a human must accept."""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from typing import Any

from rapidfuzz import fuzz, process
from rdflib import Graph
from rdflib.namespace import OWL, RDF, RDFS

from kg.load.guard import GuardError, guard, run_with_timeout
from kg.load.store import GraphStore
from kg.ops import db
from kg.settings import PROJECT_ROOT, load_config

RMKG = "https://w3id.org/rmkg/ontology#"

_LABELS_QUERY = """
PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT DISTINCT ?e ?label ?kind WHERE {
  { ?e rmkg:title ?label . BIND("output" AS ?kind) }
  UNION { ?e a rmkg:Person ; rmkg:name ?label . BIND("person" AS ?kind) }
  UNION { ?e a rmkg:Organization ; rmkg:name ?label . BIND("organisation" AS ?kind) }
  UNION { ?e a skos:Concept ; skos:prefLabel ?label .
          FILTER(STRSTARTS(STR(?e), "https://w3id.org/rmkg/id/subject/")) BIND("subject" AS ?kind) }
}
"""


@dataclass
class EntityHit:
    iri: str
    label: str
    kind: str
    score: float

    def as_dict(self) -> dict[str, Any]:
        return {"iri": self.iri, "label": self.label, "kind": self.kind, "score": round(self.score, 1)}


class EntityIndex:
    """Label index for resolving names in a question to IRIs."""

    def __init__(self, store: GraphStore) -> None:
        rows = store.query(_LABELS_QUERY)
        self.entries: list[tuple[str, str, str]] = [
            (r["e"], r["label"], r["kind"]) for r in rows if r.get("e") and r.get("label")
        ]
        self.labels = [label.lower() for _, label, _ in self.entries]
        # label -> entries that carry a persistent identifier (ORCID / ROR)
        self.identified: dict[str, list[int]] = {}
        for i, (iri, _label, _kind) in enumerate(self.entries):
            if "/orcid/" in iri or "/ror/" in iri:
                self.identified.setdefault(self.labels[i], []).append(i)

    def search(self, text: str, limit: int = 10, min_score: float = 70.0) -> list[EntityHit]:
        """Fuzzy search for a name / title fragment."""
        matches = process.extract(text.lower(), self.labels, scorer=fuzz.WRatio, limit=limit * 3)
        hits: dict[str, EntityHit] = {}
        for _label, score, idx in matches:
            iri, label, kind = self.entries[idx]
            if score >= min_score and iri not in hits:
                hits[iri] = EntityHit(iri, label, kind, float(score))
        return sorted(hits.values(), key=lambda h: -h.score)[:limit]

    def mentions(
        self, question: str, limit: int = 5, quoted_first: bool = False, prefer_identified: bool = False
    ) -> list[EntityHit]:
        """Entities whose label appears (near-verbatim) inside the question.
        Quoted phrases are resolved first; then labels of at least two words
        or six characters matched with partial_ratio >= 92.

        With ``quoted_first`` the quoted-phrase hits always outrank the
        substring hits, so a short generic label such as "organisation" can
        never push a quoted title out of the top ``limit``.

        With ``prefer_identified``, a matched name also pulls in the entities
        with exactly that name that carry an ORCID or ROR, ranked just above
        it. Unresolved per-record mentions of a person often share one name
        (one has 167 copies), and without this they fill every slot."""
        hits: dict[str, EntityHit] = {}
        for phrase in re.findall(r'"([^"]{3,})"|“([^”]{3,})”|\'([^\']{4,})\'', question):
            text = next(p for p in phrase if p)
            for hit in self.search(text, limit=2, min_score=85):
                if quoted_first:
                    hit = EntityHit(hit.iri, hit.label, hit.kind, hit.score + 100.0)
                hits.setdefault(hit.iri, hit)
        q = question.lower()
        candidates = process.extract(q, self.labels, scorer=fuzz.partial_ratio, limit=50, score_cutoff=92)
        for label, score, idx in candidates:
            if len(label) < 6 and " " not in label:
                continue
            if label not in q and score < 97:
                continue
            iri, original, kind = self.entries[idx]
            hits.setdefault(iri, EntityHit(iri, original, kind, float(score) + len(label) / 100))
        if prefer_identified:
            for hit in list(hits.values()):
                for idx in self.identified.get(hit.label.lower(), []):
                    iri, original, kind = self.entries[idx]
                    if iri not in hits or hits[iri].score < hit.score + 0.5:
                        hits[iri] = EntityHit(iri, original, kind, hit.score + 0.5)
        return sorted(hits.values(), key=lambda h: -h.score)[:limit]


def _short(term: object) -> str:
    if term is None:
        return "?"
    return str(term).replace(RMKG, "rmkg:").rsplit("/", 1)[-1]


@functools.lru_cache(maxsize=1)
def ontology_context() -> str:
    """Compact, model-readable listing of every ontology term with its definition."""
    g = Graph()
    g.parse(PROJECT_ROOT / "ontology" / "rmkg.ttl", format="turtle")
    lines = ["Classes:"]
    for cls in sorted(g.subjects(RDF.type, OWL.Class), key=str):
        if str(cls).startswith(RMKG):
            lines.append(f"  rmkg:{str(cls)[len(RMKG) :]} — {g.value(cls, RDFS.comment) or ''}")
    lines.append("Properties (domain -> range):")
    for kind in (OWL.ObjectProperty, OWL.DatatypeProperty):
        for prop in sorted(g.subjects(RDF.type, kind), key=str):
            if not str(prop).startswith(RMKG):
                continue
            dom = g.value(prop, RDFS.domain)
            rng = g.value(prop, RDFS.range)
            name = str(prop)[len(RMKG) :]
            comment = g.value(prop, RDFS.comment) or ""
            lines.append(f"  rmkg:{name} ({_short(dom)} -> {_short(rng)}) — {comment}")
    lines.append(
        "Subjects are skos:Concept with skos:prefLabel; skos:exactMatch links keywords to UNESCO concepts.\n"
        "Provenance: record graphs prov:wasGeneratedBy runs (prov:Activity with prov:startedAtTime)."
    )
    return "\n".join(lines)


@dataclass
class Example:
    question: str
    sparql: str


@functools.lru_cache(maxsize=1)
def example_library() -> tuple[Example, ...]:
    """(question, SPARQL) pairs from queries/cq and queries/examples."""
    out = []
    for path in sorted((PROJECT_ROOT / "queries").glob("*/*.rq")):
        if path.parent.name == "eval":
            continue  # never leak evaluation gold queries into prompts
        text = path.read_text(encoding="utf-8")
        first = text.splitlines()[0]
        question = re.sub(r"^#\s*(CQ:)?\s*", "", first)
        body = "\n".join(line for line in text.splitlines()[1:] if not line.startswith("PREFIX"))
        out.append(Example(question=question, sparql=body.strip()))
    return tuple(out)


def select_examples(question: str, k: int = 4) -> list[Example]:
    library = example_library()
    scored = process.extract(question, [e.question for e in library], scorer=fuzz.token_set_ratio, limit=k)
    return [library[idx] for _q, _s, idx in scored]


# ------------------------------------------------------------------ tools


class Tools:
    def __init__(self, store: GraphStore) -> None:
        self.store = store
        self._index: EntityIndex | None = None
        cfg = load_config().section("agent")
        self.timeout = float(cfg.get("sparql_timeout_seconds", 20))
        self.limit = int(cfg.get("result_limit", 200))

    @property
    def index(self) -> EntityIndex:
        if self._index is None:
            self._index = EntityIndex(self.store)
        return self._index

    def entity_lookup(self, text: str, limit: int = 5) -> list[dict[str, Any]]:
        return [h.as_dict() for h in self.index.search(text, limit=limit)]

    def ontology(self) -> str:
        return ontology_context()

    def run_sparql(self, sparql: str) -> tuple[str, list[dict[str, str]]]:
        """Guard + execute with timeout. Raises GuardError / TimeoutError."""
        guarded = guard(sparql, limit=self.limit)
        rows = run_with_timeout(lambda: self.store.query(guarded.sparql), self.timeout)
        return guarded.sparql, rows

    def get_entity(self, iri: str, limit: int = 60) -> dict[str, Any]:
        if not re.fullmatch(r"https?://[^\s<>\"]+", iri):
            raise GuardError("not an IRI")
        out_rows = self.store.query(f"SELECT ?p ?o WHERE {{ <{iri}> ?p ?o }} LIMIT {limit}")
        in_rows = self.store.query(f"SELECT ?s ?p WHERE {{ ?s ?p <{iri}> }} LIMIT {limit}")
        return {"iri": iri, "outgoing": out_rows, "incoming": in_rows}

    def impact(self, iri: str, depth: int = 3) -> dict[str, Any]:
        from kg.impact.analysis import impact

        return impact(iri, max_depth=depth, max_results=50, store=self.store)

    def propose_curation(
        self,
        kind: str,
        subject_iri: str,
        payload: dict[str, Any],
        confidence: float | None,
        origin: str = "agent",
    ) -> dict[str, Any]:
        """The only action tool: creates a *pending* suggestion. Nothing is
        written to the graph until a human accepts it."""
        if kind not in {"same_as", "licence", "subject", "triple"}:
            raise ValueError(f"unsupported suggestion kind: {kind}")
        if not re.fullmatch(r"https?://[^\s<>\"]+", subject_iri):
            raise ValueError("subject must be an IRI")
        db.init_db()
        with db.session_scope() as session:
            suggestion = db.CurationSuggestion(
                kind=kind, origin=origin, subject_iri=subject_iri, payload=payload, confidence=confidence
            )
            session.add(suggestion)
            session.flush()
            return {"id": suggestion.id, "status": "pending", "kind": kind, "subject_iri": subject_iri}
