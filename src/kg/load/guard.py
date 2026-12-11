"""SPARQL guard: what may reach the store from untrusted callers.

Checks, in order:
1. parses as a SPARQL 1.1 *query* with rdflib (updates are rejected);
2. read-only form only (SELECT/ASK, plus CONSTRUCT/DESCRIBE when allowed);
3. no federation (SERVICE);
4. only known prefixes, and every rmkg: term must exist in the ontology;
5. a LIMIT is injected (or capped) on SELECT queries.
Standard prefixes that are used but not declared are added automatically.
"""

from __future__ import annotations

import contextvars
import functools
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from rdflib import Graph
from rdflib.namespace import OWL, RDF, RDFS
from rdflib.plugins.sparql import prepareQuery

from kg.settings import PROJECT_ROOT

KNOWN_PREFIXES: dict[str, str] = {
    "rmkg": "https://w3id.org/rmkg/ontology#",
    "id": "https://w3id.org/rmkg/id/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "owl": "http://www.w3.org/2002/07/owl#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "prov": "http://www.w3.org/ns/prov#",
    "dct": "http://purl.org/dc/terms/",
    "dcterms": "http://purl.org/dc/terms/",
    "schema": "https://schema.org/",
    "dcat": "http://www.w3.org/ns/dcat#",
    "spdx": "https://spdx.org/licenses/",
    "foaf": "http://xmlns.com/foaf/0.1/",
}

RMKG_NS = KNOWN_PREFIXES["rmkg"]
_PREFIX_DECL = re.compile(r"PREFIX\s+([A-Za-z][\w-]*)?:\s*<([^>]*)>", re.I)
_PNAME_USE = re.compile(r"(?<![\w<#/])([A-Za-z][\w-]*):(?=[A-Za-z_])")
_RMKG_TERM = re.compile(r"(?:rmkg:|<https://w3id\.org/rmkg/ontology#)([A-Za-z_][\w]*)")
_LIMIT = re.compile(r"\bLIMIT\s+(\d+)\s*(OFFSET\s+\d+\s*)?$", re.I)


class GuardError(ValueError):
    """The query was rejected; the message says why (fed back to repairs)."""


@dataclass
class GuardedQuery:
    sparql: str
    form: str  # SELECT | ASK | CONSTRUCT | DESCRIBE


@functools.lru_cache(maxsize=1)
def ontology_terms() -> frozenset[str]:
    g = Graph()
    g.parse(PROJECT_ROOT / "ontology" / "rmkg.ttl", format="turtle")
    terms = set()
    for kind in (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty, RDF.Property, RDFS.Class):
        for s in g.subjects(RDF.type, kind):
            if str(s).startswith(RMKG_NS):
                terms.add(str(s)[len(RMKG_NS) :])
    # provenance counters written by the loader
    terms |= {"softwareVersion", "graphs_loaded", "graphs_unchanged", "graphs_removed", "added", "removed"}
    return frozenset(terms)


def _strip_strings_and_comments(sparql: str) -> str:
    no_iris = re.sub(r"<[^<>\s]*>", "<>", sparql)
    no_strings = re.sub(r'"""[\s\S]*?"""|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'', '""', no_iris)
    return re.sub(r"#[^\n]*", "", no_strings)


def guard(sparql: str, *, limit: int = 200, allow_graph_forms: bool = False) -> GuardedQuery:
    text = sparql.strip().strip("`")
    if text.lower().startswith("sparql\n"):
        text = text[7:]

    declared = {(m.group(1) or ""): m.group(2) for m in _PREFIX_DECL.finditer(text)}
    for prefix, iri in declared.items():
        if prefix and KNOWN_PREFIXES.get(prefix) not in (None, iri):
            raise GuardError(f"prefix '{prefix}:' must be <{KNOWN_PREFIXES[prefix]}>")
        if prefix and prefix not in KNOWN_PREFIXES:
            raise GuardError(f"unknown prefix '{prefix}:'; allowed: {', '.join(sorted(KNOWN_PREFIXES))}")

    body = _strip_strings_and_comments(text)
    used = {m.group(1) for m in _PNAME_USE.finditer(body)}
    used.discard("PREFIX")
    undeclared = sorted(p for p in used if p not in declared)
    unknown = [p for p in undeclared if p not in KNOWN_PREFIXES and p.lower() not in {"http", "https", "urn"}]
    if unknown:
        raise GuardError(f"unknown prefix(es): {', '.join(unknown)}")
    header = "".join(f"PREFIX {p}: <{KNOWN_PREFIXES[p]}>\n" for p in undeclared if p in KNOWN_PREFIXES)
    text = header + text

    if re.search(r"\bSERVICE\b", body, re.I):
        raise GuardError("SERVICE (federated queries) is not allowed")

    try:
        parsed = prepareQuery(text)
    except Exception as exc:
        raise GuardError(f"SPARQL syntax error: {exc}") from exc

    form = parsed.algebra.name  # SelectQuery | AskQuery | ConstructQuery | DescribeQuery
    form_name = form.replace("Query", "").upper()
    allowed = {"SELECT", "ASK"} | ({"CONSTRUCT", "DESCRIBE"} if allow_graph_forms else set())
    if form_name not in allowed:
        raise GuardError(f"{form_name} queries are not allowed; use {' or '.join(sorted(allowed))}")

    terms = ontology_terms()
    bad_terms = sorted({t for t in _RMKG_TERM.findall(text) if t not in terms})
    if bad_terms:
        raise GuardError(
            "unknown ontology term(s): "
            + ", ".join(f"rmkg:{t}" for t in bad_terms)
            + ". Use only terms from the ontology context."
        )

    if form_name == "SELECT":
        match = _LIMIT.search(text)
        if match is None:
            text = text.rstrip() + f"\nLIMIT {limit}"
        elif int(match.group(1)) > limit:
            text = text[: match.start(1)] + str(limit) + text[match.end(1) :]
    return GuardedQuery(sparql=text, form=form_name)


T = TypeVar("T")

# Embedded Oxigraph cannot cancel a running query. Each query therefore runs
# on its own daemon thread: a timed-out query keeps running but never blocks
# new queries or process exit. The semaphore bounds how many may run at once;
# when it is exhausted new queries fail fast ("store busy") instead of queueing
# behind abandoned ones.
MAX_CONCURRENT_QUERIES = 6
_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_QUERIES)


def run_with_timeout(fn: Callable[[], T], timeout_seconds: float, wait_for_slot: float = 5.0) -> T:
    """Run a store call with a wall-clock timeout (see the note above)."""
    if not _SLOTS.acquire(timeout=wait_for_slot):
        raise TimeoutError("store busy: too many long-running queries")
    box: dict[str, Any] = {}
    done = threading.Event()
    # Copy the caller's context so tracing spans stay nested across the thread.
    ctx = contextvars.copy_context()

    def target() -> None:
        try:
            box["value"] = ctx.run(fn)
        except BaseException as exc:  # re-raised in the caller
            box["error"] = exc
        finally:
            _SLOTS.release()
            done.set()

    threading.Thread(target=target, name="sparql", daemon=True).start()
    if not done.wait(timeout_seconds):
        raise TimeoutError(f"query exceeded {timeout_seconds}s")
    if "error" in box:
        raise box["error"]
    value: T = box["value"]
    return value
