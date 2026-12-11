"""Entity-resolution data model: person mentions aggregated from mapped graphs."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from rdflib import Graph, URIRef

from kg.ontology.ns import RMKG


def normalise_text(value: str) -> str:
    text = unicodedata.normalize("NFKD", value)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", "", text.lower()).strip()


@dataclass
class PersonView:
    """Everything known about one person node across the mapped graphs."""

    iri: str
    name: str = ""
    given: str = ""
    family: str = ""
    orcid: str | None = None
    affiliations: set[str] = field(default_factory=set)  # normalised org names + ror ids
    coauthors: set[str] = field(default_factory=set)  # normalised co-author names
    subjects: set[str] = field(default_factory=set)
    years: set[int] = field(default_factory=set)
    outputs: set[str] = field(default_factory=set)

    @property
    def block_keys(self) -> set[str]:
        """Blocking keys: family name + first initial, plus both orders of the
        first and last name tokens, so "Vergoulis Thanasis" and "Thanasis
        Vergoulis" (or "Garcia, Maria" parsed either way) share a block."""
        keys: set[str] = set()
        family = normalise_text(self.family)
        given = normalise_text(self.given)
        if family:
            keys.add(f"{family}|{given[:1]}")
        tokens = normalise_text(self.name or f"{self.given} {self.family}").split()
        if len(tokens) >= 2:
            first, last = tokens[0], tokens[-1]
            keys.add(f"{last}|{first[:1]}")
            keys.add(f"{first}|{last[:1]}")
        elif tokens:
            keys.add(f"{tokens[0]}|")
        return keys or {"|"}

    @property
    def block_key(self) -> str:
        """Primary key (kept for display and tests)."""
        return sorted(self.block_keys)[0]


def extract_person_views(graphs: list[Graph], split_identified: bool = False) -> dict[str, PersonView]:
    """Aggregate person mentions from mapped record graphs (same IRI merges).

    With split_identified=True, every ORCID-bearing person gets one view *per
    record graph* (as it would have without the identifier), keeping the ORCID
    only as ground truth. That is the evaluation protocol: identifiers collapse
    mentions at map time, so masking must happen before that collapse.
    """
    views: dict[str, PersonView] = {}
    for graph_index, g in enumerate(graphs):
        for output, person in g.subject_objects(RMKG.creator):
            if not isinstance(person, URIRef):
                continue
            key = str(person)
            if split_identified and g.value(person, RMKG.orcid) is not None:
                key = f"{person}#mention-{graph_index}"
            view = views.setdefault(key, PersonView(iri=key))
            view.outputs.add(str(output))
            name = g.value(person, RMKG.name)
            if name and not view.name:
                view.name = str(name)
            given = g.value(person, RMKG.givenName)
            if given and not view.given:
                view.given = str(given)
            family = g.value(person, RMKG.familyName)
            if family and not view.family:
                view.family = str(family)
            orcid = g.value(person, RMKG.orcid)
            if orcid:
                view.orcid = str(orcid)
            for aff in g.objects(person, RMKG.affiliation):
                aff_name = g.value(aff, RMKG.name)
                if aff_name:
                    view.affiliations.add(normalise_text(str(aff_name)))
                ror = g.value(aff, RMKG.ror)
                if ror:
                    view.affiliations.add(str(ror))
            for coauthor in g.objects(output, RMKG.creator):
                if coauthor != person:
                    co_name = g.value(coauthor, RMKG.name)
                    if co_name:
                        view.coauthors.add(normalise_text(str(co_name)))
            for subj in g.objects(output, RMKG.about):
                view.subjects.add(str(subj))
            year = g.value(output, RMKG.publicationYear)
            if year and str(year)[:4].isdigit():
                view.years.add(int(str(year)[:4]))
    return views


def load_mapped_graphs(mapped_dir: Path) -> list[Graph]:
    """Parse every mapped record file. Turtle is parsed by pyoxigraph (Rust),
    which is an order of magnitude faster than rdflib's parser on 30k files;
    the triples are then handed to rdflib graphs for the Python-side logic."""
    import pyoxigraph as ox
    from rdflib import BNode, Literal

    def term(t: object) -> URIRef | BNode | Literal:
        if isinstance(t, ox.NamedNode):
            return URIRef(t.value)
        if isinstance(t, ox.BlankNode):
            return BNode(t.value)
        assert isinstance(t, ox.Literal)
        if t.language:
            return Literal(t.value, lang=t.language)
        dt = t.datatype.value
        return Literal(t.value) if dt.endswith("#string") else Literal(t.value, datatype=URIRef(dt))

    graphs = []
    for path in sorted(mapped_dir.glob("**/*.ttl")):
        g = Graph()
        for triple in ox.parse(path=str(path), format=ox.RdfFormat.TURTLE):
            g.add((term(triple.subject), term(triple.predicate), term(triple.object)))
        graphs.append(g)
    return graphs


def build_blocks(
    views: dict[str, PersonView], require_shared_context: bool = True
) -> dict[str, list[PersonView]]:
    """Group views by blocking key. Candidate pairs come only from within a
    block, and (optionally) only when they share an affiliation or co-author."""
    blocks: dict[str, list[PersonView]] = defaultdict(list)
    for view in views.values():
        for key in view.block_keys:
            blocks[key].append(view)
    return dict(blocks)


def candidate_pairs(
    blocks: dict[str, list[PersonView]], require_shared_context: bool = True
) -> list[tuple[PersonView, PersonView]]:
    pairs = []
    seen: set[tuple[str, str]] = set()
    for members in blocks.values():
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                a, b = members[i], members[j]
                key = (a.iri, b.iri) if a.iri < b.iri else (b.iri, a.iri)
                if key in seen:
                    continue  # a pair can share several blocks
                seen.add(key)
                if require_shared_context:
                    shared = (a.affiliations & b.affiliations) or (
                        a.coauthors & b.coauthors or a.outputs & b.outputs
                    )
                    if not shared:
                        continue
                pairs.append((a, b))
    return pairs


def all_pairs(views: dict[str, PersonView]) -> int:
    n = len(views)
    return n * (n - 1) // 2
