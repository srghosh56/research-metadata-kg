"""Collaboration-network analytics with networkx.

Nodes are people after entity resolution (members of a resolved cluster are
collapsed onto the canonical IRI from the linkset); an edge joins two people
who co-created an output, weighted by the number of shared outputs. Outputs
with more than `max_authors` creators are skipped: a 122-author consortium
record would add 7,000+ edges that say little about collaboration.
"""

from __future__ import annotations

import json
from collections import Counter
from itertools import combinations
from typing import Any

import networkx as nx

from kg.load.store import GraphStore
from kg.settings import data_dir

_CREATORS = """PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
SELECT ?o ?p WHERE { ?o rmkg:creator ?p . ?p a rmkg:Person }"""
_SAMEAS = """PREFIX owl: <http://www.w3.org/2002/07/owl#>
SELECT ?a ?b WHERE { GRAPH <https://w3id.org/rmkg/id/graph/linkset> { ?a owl:sameAs ?b }
  FILTER(STRSTARTS(STR(?a), "https://w3id.org/rmkg/id/person/")) }"""
_NAMES = """PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
SELECT ?p (SAMPLE(?n) AS ?name) WHERE { ?p a rmkg:Person ; rmkg:name ?n } GROUP BY ?p"""


def collaboration_graph(store: GraphStore, max_authors: int = 50) -> nx.Graph:
    canonical = {r["a"]: r["b"] for r in store.query(_SAMEAS)}
    names = {r["p"]: r["name"] for r in store.query(_NAMES)}
    by_output: dict[str, set[str]] = {}
    for row in store.query(_CREATORS):
        person = canonical.get(row["p"], row["p"])
        by_output.setdefault(row["o"], set()).add(person)
    g = nx.Graph()
    for people in by_output.values():
        for p in people:
            g.add_node(p, name=names.get(p, ""))
        if len(people) > max_authors:
            continue
        for a, b in combinations(sorted(people), 2):
            weight = g.get_edge_data(a, b, {}).get("weight", 0)
            g.add_edge(a, b, weight=weight + 1)
    return g


def analyse(g: nx.Graph, top: int = 10, betweenness_k: int = 500, seed: int = 7) -> dict[str, Any]:
    """Degree and betweenness centrality and Louvain communities on the largest
    connected component. Betweenness is approximated from `betweenness_k`
    sampled sources (exact betweenness is O(nm))."""
    components = sorted(nx.connected_components(g), key=len, reverse=True)
    largest = g.subgraph(components[0]).copy() if components else nx.Graph()
    degree = sorted(g.degree(weight=None), key=lambda x: (-x[1], x[0]))[:top]
    k = min(betweenness_k, largest.number_of_nodes())
    betweenness = nx.betweenness_centrality(largest, k=k, seed=seed) if k else {}
    top_between = sorted(betweenness.items(), key=lambda x: (-x[1], x[0]))[:top]
    communities = nx.community.louvain_communities(largest, weight="weight", seed=seed) if k else []
    sizes = sorted((len(c) for c in communities), reverse=True)
    modularity = nx.community.modularity(largest, communities, weight="weight") if communities else 0.0

    def name(node: str) -> str:
        return str(g.nodes[node].get("name", ""))

    return {
        "nodes": g.number_of_nodes(),
        "edges": g.number_of_edges(),
        "isolated_people": sum(1 for _ in nx.isolates(g)),
        "components": len(components),
        "largest_component_nodes": largest.number_of_nodes(),
        "largest_component_share": round(largest.number_of_nodes() / max(1, g.number_of_nodes()), 3),
        "top_degree": [{"iri": n, "name": name(n), "degree": d} for n, d in degree],
        "top_betweenness": [{"iri": n, "name": name(n), "betweenness": round(b, 4)} for n, b in top_between],
        "betweenness_sample_k": k,
        "communities": len(communities),
        "largest_communities": sizes[:top],
        "modularity": round(modularity, 3),
        "community_size_histogram": dict(Counter(min(s, 100) for s in sizes).most_common(10)),
    }


def run_analytics(store: GraphStore) -> dict[str, Any]:
    report = analyse(collaboration_graph(store))
    (data_dir("eval") / "graph_analytics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
