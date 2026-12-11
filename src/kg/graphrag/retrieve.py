"""Context retrieval for vector RAG, GraphRAG and the hybrid.

GraphRAG: link entities named in the question, then expand a bounded k-hop
subgraph. Relevance pruning keeps, at each hop, the neighbours with the most
connections back into the current subgraph (ties by IRI) up to a fan-out cap,
so a 166-version dataset family cannot flood the context. The texts of the
research outputs in the subgraph are attached as passages.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from kg.agent.tools import EntityIndex
from kg.index.search import LocalIndex
from kg.load.store import GraphStore

RMKG = "https://w3id.org/rmkg/ontology#"
_EDGE_PREDICATES = [
    "creator",
    "affiliation",
    "about",
    "dependsOn",
    "derivedFrom",
    "isPartOf",
    "supplementTo",
    "references",
    "isVersionOf",
]
_PREDICATE_RANK = {p: i for i, p in enumerate(_EDGE_PREDICATES)}


@dataclass
class Context:
    passages: dict[str, str] = field(default_factory=dict)  # iri -> text
    triples: list[tuple[str, str, str]] = field(default_factory=list)  # labelled facts
    labels: dict[str, str] = field(default_factory=dict)
    seeds: list[str] = field(default_factory=list)

    def iris(self) -> set[str]:
        out = set(self.passages)
        for s, _p, o in self.triples:
            out |= {s, o}
        return out

    def render(self, max_passages: int = 12, max_triples: int = 120) -> str:
        lines: list[str] = []
        if self.triples:
            lines.append("Graph facts (subject | relation | object):")
            for s, p, o in self.triples[:max_triples]:
                lines.append(f"<{s}> {self.labels.get(s, '')} | {p} | <{o}> {self.labels.get(o, '')}")
        if self.passages:
            lines.append("Records:")
            for iri, text in list(self.passages.items())[:max_passages]:
                lines.append(f"[{iri}] {text}")
        return "\n".join(lines)

    def merge(self, other: Context) -> Context:
        merged = Context(
            passages={**self.passages, **other.passages},
            triples=list(dict.fromkeys(self.triples + other.triples)),
            labels={**self.labels, **other.labels},
            seeds=list(dict.fromkeys(self.seeds + other.seeds)),
        )
        return merged


def _doc_text(index: LocalIndex, iri: str) -> str | None:
    doc = index.docs.get(iri)
    if doc is None:
        return None
    parts = [doc.title]
    if doc.creators:
        parts.append("creators: " + "; ".join(doc.creators[:12]))
    if doc.organisations:
        parts.append("organisations: " + "; ".join(doc.organisations[:8]))
    if doc.subjects:
        parts.append("subjects: " + "; ".join(doc.subjects[:10]))
    if doc.year:
        parts.append(f"year: {doc.year}")
    return " | ".join(parts)


def vector_context(index: LocalIndex, question: str, k: int = 10) -> Context:
    ctx = Context()
    for hit in index.search(question, mode="dense", limit=k):
        text = _doc_text(index, hit.iri)
        if text:
            ctx.passages[hit.iri] = text
    return ctx


def _neighbours(store: GraphStore, iri: str, limit: int) -> list[tuple[str, str, str]]:
    """Edges of one node. The IRI is written into the patterns as a constant:
    binding it with BIND(...) first lets the engine scan every triple before
    joining, which made each hop a full-store scan."""
    values = " ".join(f"rmkg:{p}" for p in _EDGE_PREDICATES)
    out_query = f"""PREFIX rmkg: <{RMKG}>
    SELECT ?p ?o WHERE {{ VALUES ?p {{ {values} }} <{iri}> ?p ?o FILTER(isIRI(?o)) }} LIMIT {limit}"""
    in_query = f"""PREFIX rmkg: <{RMKG}>
    SELECT ?s ?p WHERE {{ VALUES ?p {{ {values} }} ?s ?p <{iri}> FILTER(isIRI(?s)) }} LIMIT {limit}"""
    edges = [(iri, r["p"].removeprefix(RMKG), r["o"]) for r in store.query(out_query)]
    edges += [(r["s"], r["p"].removeprefix(RMKG), iri) for r in store.query(in_query)]
    return list(dict.fromkeys(edges))


def _labels(store: GraphStore, iris: set[str]) -> dict[str, str]:
    if not iris:
        return {}
    values = " ".join(f"<{i}>" for i in sorted(iris))
    query = f"""PREFIX rmkg: <{RMKG}> PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
    SELECT ?e (SAMPLE(?l) AS ?label) WHERE {{ VALUES ?e {{ {values} }}
      ?e rmkg:title|rmkg:name|skos:prefLabel ?l }} GROUP BY ?e"""
    return {r["e"]: r["label"] for r in store.query(query) if "label" in r}


def _prune(candidates: Counter[str], rank: dict[str, int], fanout: int) -> list[str]:
    """Keep ``fanout`` neighbours, sharing the budget across edge types.

    Neighbours are grouped by the predicate that reached them and taken
    round-robin, most connected first inside each group. A global "most
    connected first" cut let one edge type crowd out the rest: an article
    with 112 references lost its 5 creators, and a person with many outputs
    lost their affiliations.
    """
    groups: dict[int, list[str]] = {}
    for node in sorted(candidates, key=lambda n: (-candidates[n], n)):
        groups.setdefault(rank[node], []).append(node)
    queues = [groups[r] for r in sorted(groups)]
    kept: list[str] = []
    depth = 0
    while len(kept) < fanout and any(depth < len(q) for q in queues):
        for queue in queues:
            if depth < len(queue) and len(kept) < fanout:
                kept.append(queue[depth])
        depth += 1
    return kept


def graph_context(
    store: GraphStore,
    index: LocalIndex,
    entities: EntityIndex,
    question: str,
    hops: int = 2,
    fanout: int = 40,
    per_node_limit: int = 400,
) -> Context:
    ctx = Context()
    seeds = [h.iri for h in entities.mentions(question, limit=3, quoted_first=True, prefer_identified=True)]
    ctx.seeds = seeds
    frontier = list(seeds)
    seen = set(seeds)
    for _ in range(hops):
        candidates: Counter[str] = Counter()
        rank: dict[str, int] = {}
        edges: dict[str, list[tuple[str, str, str]]] = {}
        for node in frontier:
            for s, p, o in _neighbours(store, node, per_node_limit):
                other = o if s == node else s
                if other in seen:
                    ctx.triples.append((s, p, o))
                    continue
                candidates[other] += 1
                edge_rank = _PREDICATE_RANK.get(p, len(_EDGE_PREDICATES))
                rank[other] = min(rank.get(other, edge_rank), edge_rank)
                edges.setdefault(other, []).append((s, p, o))
        kept = _prune(candidates, rank, fanout)
        for node in kept:
            ctx.triples.extend(edges[node])
        seen |= set(kept)
        frontier = kept
    ctx.triples = list(dict.fromkeys(ctx.triples))
    ctx.labels = _labels(store, ctx.iris())
    for iri in sorted(ctx.iris()):
        text = _doc_text(index, iri)
        if text:
            ctx.passages[iri] = text
    return ctx
