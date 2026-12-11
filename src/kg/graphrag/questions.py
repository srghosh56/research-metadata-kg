"""Templated relation questions with gold answers computed by SPARQL.

Five templates x 10 entities, chosen deterministically from the graph. Gold is
a set of names; ties at the cut-off are all gold (so `top 3` may have more).
`evidence` holds the IRIs of the gold entities, used for citation precision.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kg.load.store import GraphStore

P = """PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
"""


@dataclass
class Question:
    id: str
    template: str
    question: str
    gold: list[str]
    top: int
    evidence: list[str] = field(default_factory=list)


def _top_with_ties(rows: list[dict[str, str]], key: str, count: str, top: int) -> list[dict[str, str]]:
    rows = sorted(rows, key=lambda r: (-int(r[count]), r[key]))
    if len(rows) <= top:
        return rows
    cutoff = int(rows[top - 1][count])
    return [r for r in rows if int(r[count]) >= cutoff]


def _candidates(store: GraphStore, query: str, limit: int) -> list[dict[str, str]]:
    """Candidate entities from a single-pattern aggregation (cheap on any store)."""
    return store.query(P + query + f" LIMIT {limit}")


def _gold(store: GraphStore, query: str) -> list[dict[str, str]]:
    """Gold rows from a query anchored on one entity (fast even on large graphs)."""
    return store.query(P + query)


def _lookup(
    store: GraphStore, var: str, iris: list[str], pattern: str, chunk: int = 400
) -> list[dict[str, str]]:
    """Run `pattern` for every IRI bound to ?var, in VALUES batches. Each batch
    is an indexed lookup, so a multi-hop question is answered hop by hop
    instead of by one large join the planner may order badly."""
    rows: list[dict[str, str]] = []
    for start in range(0, len(iris), chunk):
        values = " ".join(f"<{i}>" for i in iris[start : start + chunk])
        rows += store.query(P + f"SELECT DISTINCT * WHERE {{ VALUES ?{var} {{ {values} }} {pattern} }}")
    return rows


def _orgs_by_subject(store: GraphStore, subject: str) -> list[dict[str, str]]:
    """Organisations (with ROR) of the creators of outputs about a subject,
    with the number of distinct such outputs each — computed hop by hop."""
    outputs = [r["o"] for r in _gold(store, f"SELECT DISTINCT ?o WHERE {{ ?o rmkg:about <{subject}> }}")]
    creators = _lookup(store, "o", outputs, "?o rmkg:creator ?p .")
    people = sorted({r["p"] for r in creators})
    affs = _lookup(store, "p", people, "?p rmkg:affiliation ?org . ?org rmkg:ror ?r ; rmkg:name ?name .")
    org_names: dict[str, str] = {}
    orgs_of: dict[str, set[str]] = {}
    for r in affs:
        org_names.setdefault(r["org"], r["name"])
        orgs_of.setdefault(r["p"], set()).add(r["org"])
    outputs_of: dict[str, set[str]] = {}
    for r in creators:
        for org in orgs_of.get(r["p"], ()):
            outputs_of.setdefault(org, set()).add(r["o"])
    return [{"org": o, "label": org_names[o], "n": str(len(xs))} for o, xs in outputs_of.items()]


def _subjects_by_org(store: GraphStore, org: str) -> list[dict[str, str]]:
    people = [r["p"] for r in _gold(store, f"SELECT DISTINCT ?p WHERE {{ ?p rmkg:affiliation <{org}> }}")]
    outputs = sorted({r["x"] for r in _lookup(store, "p", people, "?x rmkg:creator ?p .")})
    about = _lookup(store, "x", outputs, "?x rmkg:about ?s . ?s skos:prefLabel ?l .")
    labels: dict[str, str] = {}
    outputs_of: dict[str, set[str]] = {}
    for r in about:
        labels.setdefault(r["s"], r["l"])
        outputs_of.setdefault(r["s"], set()).add(r["x"])
    return [{"s": s_, "label": labels[s_], "n": str(len(xs))} for s_, xs in outputs_of.items()]


def build_questions(
    store: GraphStore, per_template: int = 10, seen_questions: frozenset[str] = frozenset()
) -> list[Question]:
    """Entities are chosen by cheap aggregations over one triple pattern, then
    each gold answer comes from a query anchored on that entity. Whole-graph
    multi-join aggregations are avoided: on the embedded store they take
    minutes (RESULTS.md, Cypher vs SPARQL).

    ``seen_questions`` builds a held-out set: those questions are skipped and the
    next entities in each ranking are used instead."""
    qs: list[Question] = []
    held_out = bool(seen_questions)

    # T1: organisations co-creating outputs about a subject
    subjects = _candidates(
        store,
        """SELECT ?s (COUNT(DISTINCT ?o) AS ?n) WHERE { ?o rmkg:about ?s }
          GROUP BY ?s ORDER BY DESC(?n) ?s""",
        per_template * (8 if held_out else 4),
    )
    for s in subjects:
        if sum(q.template == "orgs_by_subject" for q in qs) >= per_template:
            break
        rows = _orgs_by_subject(store, s["s"])
        label = _gold(store, f"SELECT ?l WHERE {{ <{s['s']}> skos:prefLabel ?l }} LIMIT 1")
        if len(rows) < 4 or not label:
            continue
        text = f'Which organisations most often co-create outputs about "{label[0]["l"]}", and how many each?'
        if text in seen_questions:
            continue
        gold = _top_with_ties(rows, "org", "n", 3)
        i = sum(q.template == "orgs_by_subject" for q in qs)
        qs.append(
            Question(
                f"t1-{i:02d}",
                "orgs_by_subject",
                text,
                [g["label"] for g in gold],
                3,
                [g["org"] for g in gold],
            )
        )

    # T2 / T3: co-authors and affiliations of people with an ORCID
    candidates = _candidates(
        store,
        """SELECT ?p (COUNT(DISTINCT ?o) AS ?n) WHERE { ?o rmkg:creator ?p . FILTER(STRSTARTS(STR(?p),
        "https://w3id.org/rmkg/id/person/orcid/")) } GROUP BY ?p ORDER BY DESC(?n) ?p""",
        per_template * 6,
    )
    # every third person, so the held-out people rank just below the development ones
    people = candidates[1 if held_out else 0 :: 3][:per_template]
    for i, p in enumerate(people):
        name = _gold(store, f"SELECT ?n WHERE {{ <{p['p']}> rmkg:name ?n }} LIMIT 1")
        person_name = name[0]["n"] if name else p["p"]
        rows = _gold(
            store,
            f"""SELECT ?c (SAMPLE(?nm) AS ?label) (COUNT(DISTINCT ?o) AS ?n) WHERE {{
              ?o rmkg:creator <{p["p"]}> , ?c . ?c rmkg:name ?nm FILTER(?c != <{p["p"]}>) }} GROUP BY ?c""",
        )
        if rows and f"Who most often co-creates research outputs with {person_name}?" not in seen_questions:
            gold = _top_with_ties(rows, "c", "n", 3)
            qs.append(
                Question(
                    f"t2-{i:02d}",
                    "coauthors",
                    f"Who most often co-creates research outputs with {person_name}?",
                    [g["label"] for g in gold],
                    3,
                    [g["c"] for g in gold],
                )
            )
        affs = _gold(
            store,
            f"""SELECT ?org (SAMPLE(?nm) AS ?label) WHERE {{
              <{p["p"]}> rmkg:affiliation ?org . ?org rmkg:name ?nm }} GROUP BY ?org""",
        )
        if affs and f"Which organisations is {person_name} affiliated with?" not in seen_questions:
            qs.append(
                Question(
                    f"t3-{i:02d}",
                    "affiliations",
                    f"Which organisations is {person_name} affiliated with?",
                    sorted({r["label"] for r in affs}),
                    len(affs),
                    [r["org"] for r in affs],
                )
            )

    # T4: subjects an organisation works on most
    orgs = _candidates(
        store,
        """SELECT ?org (COUNT(DISTINCT ?p) AS ?n) WHERE { ?p rmkg:affiliation ?org .
          FILTER(STRSTARTS(STR(?org),
        "https://w3id.org/rmkg/id/org/ror/")) } GROUP BY ?org ORDER BY DESC(?n) ?org""",
        per_template * (6 if held_out else 3),
    )
    t4 = 0
    for o in orgs:
        if t4 >= per_template:
            break
        name = _gold(store, f"SELECT ?n WHERE {{ <{o['org']}> rmkg:name ?n }} LIMIT 1")
        rows = _subjects_by_org(store, o["org"])
        if len(rows) < 5 or not name:
            continue
        text = f"Which subjects does {name[0]['n']} produce the most research outputs about?"
        if text in seen_questions:
            continue
        gold = _top_with_ties(rows, "s", "n", 3)
        qs.append(
            Question(
                f"t4-{t4:02d}",
                "subjects_by_org",
                text,
                [g["label"] for g in gold],
                3,
                [g["s"] for g in gold],
            )
        )
        t4 += 1

    # T5: organisations behind one output (outputs sampled from those organisations)
    t5 = 0
    seen: set[str] = set()
    for o in orgs:
        if t5 >= per_template:
            break
        outputs = _gold(
            store,
            f"""SELECT DISTINCT ?x WHERE {{ ?p rmkg:affiliation <{o["org"]}> .
              ?x rmkg:creator ?p }} LIMIT 3""",
        )
        for out in outputs:
            if t5 >= per_template or out["x"] in seen:
                continue
            seen.add(out["x"])
            rows = _gold(
                store,
                f"""SELECT ?org (SAMPLE(?nm) AS ?label) WHERE {{
                  <{out["x"]}> rmkg:creator ?p . ?p rmkg:affiliation ?org .
                    ?org rmkg:ror ?r ; rmkg:name ?nm }}
                GROUP BY ?org""",
            )
            title = _gold(store, f"SELECT ?t WHERE {{ <{out['x']}> rmkg:title ?t }} LIMIT 1")
            if not (2 <= len(rows) <= 6) or not title:
                continue
            text = f'Which organisations do the creators of "{title[0]["t"][:150]}" belong to?'
            if text in seen_questions or any(q.question == text for q in qs):
                continue
            qs.append(
                Question(
                    f"t5-{t5:02d}",
                    "orgs_of_output",
                    text,
                    sorted({r["label"] for r in rows}),
                    len(rows),
                    [r["org"] for r in rows],
                )
            )
            t5 += 1
    return qs


def cached_questions(
    store: GraphStore, path: Path, per_template: int = 10, seen_questions: frozenset[str] = frozenset()
) -> list[Question]:
    """Build once, then reuse (the gold answers belong to the current slice)."""
    if path.exists():
        return [Question(**q) for q in json.loads(path.read_text(encoding="utf-8"))]
    questions = build_questions(store, per_template, seen_questions)
    path.write_text(json.dumps(as_dicts(questions), indent=1), encoding="utf-8")
    return questions


FREE_FORM = [
    "Which research communities in this graph connect COVID-19 data work with research software engineering?",
    "Who are the most connected people around the OpenAIRE infrastructure work, and what do they produce?",
    "What kinds of outputs does RWTH Aachen University contribute, and on which topics?",
    "Which datasets about SARS-CoV-2 were produced by more than one organisation?",
    "How are the multiplexed histology COVID-19 lung datasets related to each other?",
    "Which software projects have the most released versions, and who maintains them?",
    "Which organisations collaborate with the National Research Council most often?",
    "What topics do the outputs of Juan M. Banda cover, and who are the collaborators?",
    "Which people link the University of Minho to other organisations through shared outputs?",
    "Which subjects are shared between software and datasets in this graph?",
    "Which outputs about open science were created by people at more than one institution?",
    "What do the creators of FlowKit work on besides FlowKit itself?",
    "Which organisations appear on outputs about soil data, and how are they connected?",
    "Which outputs reference or supplement other outputs about COVID-19?",
    "Who works with Paolo Manghi, and through which organisations are they connected?",
]


def as_dicts(questions: list[Question]) -> list[dict[str, Any]]:
    return [q.__dict__ for q in questions]
