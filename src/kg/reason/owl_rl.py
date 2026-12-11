"""OWL 2 RL materialisation into the `inferred` named graph."""

from __future__ import annotations

from typing import Any

import owlrl
from rdflib import Graph
from rdflib.namespace import OWL, RDF

from kg.load.run import INFERRED_GRAPH, PROV_GRAPH
from kg.load.store import EmbeddedStore, open_store
from kg.logging import get_logger

log = get_logger(__name__)

# The thesaurus is a large SKOS hierarchy; it adds no OWL axioms we rely on,
# and materialising over it in pure Python would dominate the run time.
VOCAB_GRAPH = "https://w3id.org/rmkg/id/graph/vocab/unesco"
# Identity is not materialised: OWL 2 RL's sameAs rules copy every triple of
# every cluster member onto every other member (quadratic per cluster; a
# 166-member cluster alone dominates). The linkset stays queryable and the
# canonical IRI is resolved at query time instead (DECISIONS D-016).
LINKSET_GRAPH = "https://w3id.org/rmkg/id/graph/linkset"
SKIP_GRAPHS = {INFERRED_GRAPH, PROV_GRAPH, VOCAB_GRAPH, LINKSET_GRAPH}


def materialise(store: EmbeddedStore | None = None) -> dict[str, int]:
    """Compute the OWL 2 RL closure of (data + ontology) and store only the
    *new* triples in the inferred graph. Re-running replaces it (idempotent)."""
    store = store or open_store()

    from rdflib import Literal

    from kg.load.run import ONTOLOGY_GRAPH

    # Data triples with literal objects are left out: the only RL rules they
    # trigger are equivalent/sub-property copies (title -> schema:name ...),
    # which would roughly double the store without answering any extra
    # competency question. Those equivalences stay a query-time concern.
    asserted = Graph()
    for graph_iri in store.named_graphs():
        if graph_iri in SKIP_GRAPHS:
            continue
        keep_literals = graph_iri == ONTOLOGY_GRAPH
        for s_, p_, o_ in store.rdflib_graph(graph_iri):
            if keep_literals or not isinstance(o_, Literal):
                asserted.add((s_, p_, o_))

    closure = Graph()
    for triple in asserted:
        closure.add(triple)
    owlrl.DeductiveClosure(owlrl.OWLRL_Semantics, axiomatic_triples=False, datatype_axioms=False).expand(
        closure
    )

    from rdflib import BNode, URIRef

    inferred = Graph()
    for s, p, o in closure:
        # owlrl works on generalised graphs; keep only valid RDF triples.
        if not isinstance(s, URIRef | BNode) or not isinstance(p, URIRef):
            continue
        # Drop RL tautologies that every individual satisfies (eq-ref
        # reflexive sameAs, owl:Thing typing): true, but pure noise.
        if p == OWL.sameAs and s == o:
            continue
        if p == RDF.type and o == OWL.Thing:
            continue
        if (s, p, o) not in asserted:
            inferred.add((s, p, o))

    removed, added = store.replace_graph(INFERRED_GRAPH, inferred.serialize(format="turtle"))
    stats = {"asserted": len(asserted), "closure": len(closure), "inferred": added}
    log.info("reasoning done", stats=stats)
    return stats


def compare_competency_questions(store: EmbeddedStore | None = None) -> list[dict[str, Any]]:
    """Row counts for every CQ with and without the inferred graph.

    Both variants run over in-memory rdflib datasets built from the store's
    named graphs, so the comparison is engine-identical.
    """
    from rdflib import Dataset, URIRef

    from kg.settings import PROJECT_ROOT

    store = store or open_store()
    without = Dataset(default_union=True)
    with_inf = Dataset(default_union=True)
    for graph_iri in store.named_graphs():
        g = store.rdflib_graph(graph_iri)
        target_with = with_inf.graph(URIRef(graph_iri))
        for triple in g:
            target_with.add(triple)
        if graph_iri != INFERRED_GRAPH:
            target_without = without.graph(URIRef(graph_iri))
            for triple in g:
                target_without.add(triple)

    results = []
    for cq in sorted((PROJECT_ROOT / "queries" / "cq").glob("cq*.rq")):
        query = cq.read_text(encoding="utf-8")
        n_without = len(list(without.query(query)))
        n_with = len(list(with_inf.query(query)))
        results.append(
            {
                "cq": cq.stem,
                "without_inference": n_without,
                "with_inference": n_with,
                "changed": n_with != n_without,
            }
        )
    return results
