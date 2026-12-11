"""Namespaces and IRI minting for the whole pipeline."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import quote

from rdflib import Namespace
from rdflib.namespace import DCTERMS, FOAF, PROV, RDF, RDFS, SKOS, XSD

RMKG = Namespace("https://w3id.org/rmkg/ontology#")
RMKGI = Namespace("https://w3id.org/rmkg/id/")
SCHEMA = Namespace("https://schema.org/")
DCAT = Namespace("http://www.w3.org/ns/dcat#")
SPDX_LICENSES = "https://spdx.org/licenses/"

__all__ = [
    "DCAT",
    "DCTERMS",
    "FOAF",
    "PROV",
    "RDF",
    "RDFS",
    "RMKG",
    "RMKGI",
    "SCHEMA",
    "SKOS",
    "SPDX_LICENSES",
    "XSD",
    "org_iri",
    "output_iri",
    "person_iri",
    "run_iri",
    "subject_iri",
]

_DOI_RE = re.compile(r"(10\.\d{4,9}/\S+)")
_ORCID_RE = re.compile(r"(\d{4}-\d{4}-\d{4}-\d{3}[\dX])")
_ROR_RE = re.compile(r"ror\.org/(0[a-z0-9]{8})")


def normalise_doi(value: str) -> str | None:
    """'https://doi.org/10.5281/Zenodo.1' -> '10.5281/zenodo.1'."""
    match = _DOI_RE.search(value.strip())
    return match.group(1).rstrip(".,;").lower() if match else None


def normalise_orcid(value: str) -> str | None:
    match = _ORCID_RE.search(value.strip())
    return match.group(1).upper() if match else None


def normalise_ror(value: str) -> str | None:
    text = value.strip()
    match = _ROR_RE.search(text)
    if match:
        return match.group(1)
    if re.fullmatch(r"0[a-z0-9]{8}", text):
        return text
    return None


def output_iri(doi: str | None, fallback_key: str | None = None) -> str:
    if doi and (norm := normalise_doi(doi)):
        return f"{RMKGI}output/doi/{quote(norm, safe='')}"
    key = fallback_key or ""
    digest = hashlib.sha256(key.encode()).hexdigest()[:16]
    return f"{RMKGI}output/local/{digest}"


def person_iri(orcid: str | None, name: str | None = None, context: str = "") -> str:
    if orcid and (norm := normalise_orcid(orcid)):
        return f"{RMKGI}person/orcid/{norm}"
    digest = hashlib.sha256(f"{name or ''}|{context}".encode()).hexdigest()[:16]
    return f"{RMKGI}person/local/{digest}"


def org_iri(ror: str | None, name: str | None = None) -> str:
    if ror and (norm := normalise_ror(ror)):
        return f"{RMKGI}org/ror/{norm}"
    digest = hashlib.sha256((name or "").strip().lower().encode()).hexdigest()[:16]
    return f"{RMKGI}org/local/{digest}"


def subject_key(label: str) -> str:
    """Case-, punctuation- and spacing-insensitive key for a keyword, Unicode
    aware so non-Latin keywords keep their own concept ("COVID-19." and
    "covid 19" share a key; a Cyrillic phrase does not collapse into it)."""
    import unicodedata

    text = unicodedata.normalize("NFKC", label).casefold()
    return re.sub(r"[\W_]+", "-", text).strip("-")[:80]


def subject_label(label: str) -> str:
    """Canonical display label for a keyword concept: its key with spaces."""
    return subject_key(label).replace("-", " ")


def subject_iri(scheme_iri: str | None, label: str) -> str:
    if scheme_iri:
        return scheme_iri  # an existing SKOS concept IRI
    slug = subject_key(label)
    if not slug:
        slug = hashlib.sha256(label.encode()).hexdigest()[:12]
    return f"{RMKGI}subject/{quote(slug, safe='-')}"


def run_iri(run_id: str) -> str:
    return f"{RMKGI}run/{run_id}"


def graph_iri(source: str, record_id: str) -> str:
    return f"{RMKGI}graph/{quote(source, safe='')}/{quote(record_id, safe='')}"
