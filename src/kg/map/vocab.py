"""SKOS subject vocabulary (UNESCO Thesaurus): download, load, link keywords.

The thesaurus is stored as its own named graph with its licence recorded in
that graph's provenance. Source keywords (lifted to local skos:Concepts by the
crosswalks) are linked to thesaurus concepts with skos:exactMatch when a
normalised prefLabel/altLabel matches exactly; fuzzy matching is left to
enrichment (src/kg/enrich), which goes through human review.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from pathlib import Path

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS, PROV, RDF, SKOS

from kg.harvest.http import PoliteClient
from kg.logging import get_logger
from kg.ontology.ns import RMKGI
from kg.settings import data_dir, load_config

log = get_logger(__name__)

VOCAB_GRAPH = f"{RMKGI}graph/vocab/unesco"
SUBJECT_LINKS_GRAPH = f"{RMKGI}graph/subject-links"


def _norm(label: str) -> str:
    text = unicodedata.normalize("NFKD", label)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


async def download_vocabulary() -> Path:
    cfg = load_config().authorities.get("skos_vocabulary", {})
    url = str(cfg["download_url"])
    client = PoliteClient("unesco", 0.2)
    try:
        response = await client.get(url)
        body = response.content if response is not None else client.cached_body(url)
    finally:
        await client.aclose()
    if body is None:
        raise RuntimeError(f"could not download vocabulary from {url}")
    path = data_dir("vocab") / "unesco-thesaurus.ttl"
    path.write_bytes(body)
    return path


def vocabulary_graph(path: Path) -> Graph:
    """The thesaurus plus provenance/licence statements about its graph."""
    cfg = load_config().authorities.get("skos_vocabulary", {})
    g = Graph()
    g.parse(path, format="turtle")
    node = URIRef(VOCAB_GRAPH)
    g.add((node, DCTERMS.license, URIRef("https://creativecommons.org/licenses/by-sa/3.0/igo/")))
    g.add((node, DCTERMS.rightsHolder, Literal("UNESCO")))
    g.add((node, DCTERMS.title, Literal(str(cfg.get("name", "UNESCO Thesaurus")))))
    g.add((node, PROV.wasDerivedFrom, URIRef(str(cfg.get("download_url")))))
    return g


def label_index(vocab: Graph, lang: str = "en") -> dict[str, URIRef]:
    """Normalised English pref/alt label -> concept IRI (prefLabel wins)."""
    index: dict[str, URIRef] = {}
    for predicate in (SKOS.altLabel, SKOS.prefLabel):  # prefLabel second so it overrides
        for concept, label in vocab.subject_objects(predicate):
            english = isinstance(label, Literal) and (label.language or "en").startswith(lang)
            if english and isinstance(concept, URIRef):
                index[_norm(str(label))] = concept
    return index


def link_keywords(mapped_graphs: list[Graph], index: dict[str, URIRef]) -> Graph:
    """skos:exactMatch from local keyword concepts to thesaurus concepts."""
    links = Graph()
    for g in mapped_graphs:
        for concept in g.subjects(RDF.type, SKOS.Concept):
            label = g.value(concept, SKOS.prefLabel)
            if label is None:
                continue
            target = index.get(_norm(str(label)))
            if target is not None:
                links.add((concept, SKOS.exactMatch, target))
    return links


def load_vocabulary_and_links(store_path: Path | None = None) -> dict[str, int]:
    from kg.link.model import load_mapped_graphs
    from kg.load.store import open_store

    path = data_dir("vocab") / "unesco-thesaurus.ttl"
    if not path.exists():
        path = asyncio.run(download_vocabulary())
    vocab = vocabulary_graph(path)
    store = open_store(store_path)
    store.replace_graph(VOCAB_GRAPH, vocab.serialize(format="turtle"))
    links = link_keywords(load_mapped_graphs(data_dir("mapped")), label_index(vocab))
    store.replace_graph(SUBJECT_LINKS_GRAPH, links.serialize(format="turtle"))
    concepts = sum(1 for _ in vocab.subjects(RDF.type, SKOS.Concept))
    stats = {"vocab_triples": len(vocab), "concepts": concepts, "keyword_links": len(links)}
    log.info("vocabulary loaded", stats=stats)
    return stats
