"""Generic crosswalk mapper: YAML declarations in, ontology triples out.

A crosswalk file declares, per source format, where in the source document
each ontology property's values live (dotted paths for JSON/YAML, XPath for
XML) and which transforms to apply. One engine interprets all crosswalks, so
supporting a new source means writing a YAML file, not code.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from lxml import etree
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, SKOS, XSD

from kg.logging import get_logger
from kg.ontology import ns
from kg.ontology.ns import RMKG, SPDX_LICENSES
from kg.settings import PROJECT_ROOT

log = get_logger(__name__)

MAPPINGS_DIR = PROJECT_ROOT / "mappings"

# ---------------------------------------------------------------- transforms

_SPDX_BY_TOKEN = {
    "cc-by-4.0": "CC-BY-4.0",
    "cc-by-sa-4.0": "CC-BY-SA-4.0",
    "cc-by-nc-4.0": "CC-BY-NC-4.0",
    "cc-by-3.0": "CC-BY-3.0",
    "cc0-1.0": "CC0-1.0",
    "cc-zero": "CC0-1.0",
    "mit": "MIT",
    "apache-2.0": "Apache-2.0",
    "gpl-3.0": "GPL-3.0-only",
    "gpl-3.0+": "GPL-3.0-or-later",
    "bsd-3-clause": "BSD-3-Clause",
    "lgpl-3.0": "LGPL-3.0-only",
    "agpl-3.0": "AGPL-3.0-only",
    "mpl-2.0": "MPL-2.0",
    "isc": "ISC",
    "epl-2.0": "EPL-2.0",
}
_OSI_URL_RE = re.compile(r"opensource\.org/licenses?/([A-Za-z0-9.\-+]+?)(?:\.php|\.html)?/?$")
_GNU_URLS = {
    "gnu.org/licenses/agpl": "AGPL-3.0-only",
    "gnu.org/licenses/gpl-3.0": "GPL-3.0-only",
    "gnu.org/licenses/gpl.": "GPL-3.0-only",
    "gnu.org/licenses/lgpl-3.0": "LGPL-3.0-only",
    "gnu.org/licenses/lgpl.": "LGPL-3.0-only",
    "gnu.org/licenses/old-licenses/gpl-2.0": "GPL-2.0-only",
}
_CC_URL_RE = re.compile(r"creativecommons\.org/(licenses|publicdomain)/([a-z\-]+)/(\d\.\d)")
_SPDX_URL_RE = re.compile(r"spdx\.org/licenses/([A-Za-z0-9.\-+]+?)(?:\.html|\.json)?/?$")


_SPDX_BY_NAME = {
    "creative commons attribution 4.0 international": "CC-BY-4.0",
    "creative commons attribution share alike 4.0 international": "CC-BY-SA-4.0",
    "creative commons attribution non commercial 4.0 international": "CC-BY-NC-4.0",
    "creative commons attribution non commercial share alike 4.0 international": "CC-BY-NC-SA-4.0",
    "creative commons attribution non commercial no derivatives 4.0 international": "CC-BY-NC-ND-4.0",
    "creative commons attribution no derivatives 4.0 international": "CC-BY-ND-4.0",
    "creative commons zero v1.0 universal": "CC0-1.0",
    "creative commons attribution 3.0 unported": "CC-BY-3.0",
    "mit license": "MIT",
    "apache license 2.0": "Apache-2.0",
    "gnu general public license v3.0 only": "GPL-3.0-only",
    "gnu general public license v3.0 or later": "GPL-3.0-or-later",
    'bsd 3-clause "new" or "revised" license': "BSD-3-Clause",
    "european union public license 1.1": "EUPL-1.1",
    "european union public license 1.2": "EUPL-1.2",
}


def licence_to_spdx(value: str) -> str | None:
    """Map a licence string/URL/name to an SPDX IRI; None when unknown."""
    text = value.strip()
    if text.lower() in _SPDX_BY_NAME:
        return SPDX_LICENSES + _SPDX_BY_NAME[text.lower()]
    if match := _SPDX_URL_RE.search(text):
        return SPDX_LICENSES + match.group(1)
    if match := _OSI_URL_RE.search(text):
        ident = match.group(1)
        return SPDX_LICENSES + _SPDX_BY_TOKEN.get(ident.lower(), ident)
    for fragment, ident in _GNU_URLS.items():
        if fragment in text:
            return SPDX_LICENSES + ident
    if match := _CC_URL_RE.search(text):
        kind, code, version = match.groups()
        if kind == "publicdomain" or code == "zero":
            return SPDX_LICENSES + "CC0-1.0"
        return f"{SPDX_LICENSES}CC-{'-'.join(p.upper() for p in code.split('-'))}-{version}"
    token = re.sub(r"\s+", "-", text.lower()).strip("-")
    if token in _SPDX_BY_TOKEN:
        return SPDX_LICENSES + _SPDX_BY_TOKEN[token]
    if re.fullmatch(r"[A-Za-z0-9.\-+]{2,40}", text) and text.lower() in _SPDX_BY_TOKEN:
        return SPDX_LICENSES + _SPDX_BY_TOKEN[text.lower()]
    return None


_DATE_FORMATS = ["%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%d %B %Y", "%B %d, %Y"]


def normalise_date(value: str) -> tuple[str, URIRef] | None:
    """Return (lexical, datatype): full dates become xsd:date, years xsd:gYear."""
    text = value.strip()
    if re.fullmatch(r"\d{4}", text):
        return text, XSD.gYear
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(text[:19], fmt).date().isoformat(), XSD.date
        except ValueError:
            continue
    if match := re.match(r"(\d{4})-(\d{2})-(\d{2})", text):
        return match.group(0), XSD.date
    if match := re.match(r"(\d{4})", text):
        return match.group(1), XSD.gYear
    return None


_TAG_RE = re.compile(r"<[^>]+>")


def strip_html(value: str) -> str | None:
    """Zenodo descriptions arrive as (sometimes double-)escaped HTML."""
    import html

    text = value
    for _ in range(2):
        text = html.unescape(text)
    text = _TAG_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def split_name(value: str) -> tuple[str | None, str | None]:
    """'Family, Given' -> (given, family); 'Given Family' -> best effort."""
    text = value.strip()
    if "," in text:
        family, _, given = text.partition(",")
        return given.strip() or None, family.strip() or None
    parts = text.rsplit(" ", 1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return None, text or None


_LANG_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
_ISO639_2_TO_1 = {"eng": "en", "ger": "de", "deu": "de", "fre": "fr", "fra": "fr", "spa": "es"}


def normalise_lang(value: str) -> str | None:
    tag = value.strip().lower().replace("_", "-")
    tag = _ISO639_2_TO_1.get(tag, tag)
    return tag if _LANG_RE.match(tag) else None


# ---------------------------------------------------------------- path engine


def json_path(data: Any, path: str) -> list[Any]:
    """Resolve a dotted path. `*` iterates lists; missing keys yield nothing.
    A non-list value where `*` is expected is treated as a one-element list,
    which absorbs the common single-vs-list JSON irregularity."""
    current: list[Any] = [data]
    if not path:
        return current
    for segment in path.split("."):
        nxt: list[Any] = []
        for item in current:
            if segment == "*":
                if isinstance(item, list):
                    nxt.extend(item)
                elif item is not None:
                    nxt.append(item)
            elif isinstance(item, dict) and segment in item:
                value = item[segment]
                if value is not None:
                    nxt.append(value)
        current = nxt
    return current


def json_path_strings(data: Any, path: str) -> list[str]:
    return [str(v) for v in json_path(data, path) if isinstance(v, str | int | float) and str(v).strip()]


# ---------------------------------------------------------------- crosswalk model


@dataclass
class FieldSpec:
    target: str
    path: str
    lang_path: str | None = None
    lang: str | None = None
    datatype: str | None = None  # "date" applies normalise_date
    transforms: list[str] = field(default_factory=list)
    is_iri: bool = False


@dataclass
class Crosswalk:
    name: str
    kind: str  # json | xml
    format: str
    doc: str = ""
    namespaces: dict[str, str] = field(default_factory=dict)
    record_root: str = ""
    iri_doi_path: str = ""
    iri_fallback_path: str = ""
    type_path: str = ""
    type_map: dict[str, str] = field(default_factory=dict)
    type_default: str = "OtherOutput"
    fields: list[FieldSpec] = field(default_factory=list)
    agents: dict[str, Any] = field(default_factory=dict)
    subjects_path: str = ""
    relations: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> Crosswalk:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        fields = [
            FieldSpec(
                target=f["target"],
                path=f["path"],
                lang_path=f.get("lang_path"),
                lang=f.get("lang"),
                datatype=f.get("datatype"),
                transforms=f.get("transforms", []),
                is_iri=bool(f.get("is_iri", False)),
            )
            for f in raw.get("fields", [])
        ]
        return cls(
            name=path.stem,
            kind=raw["kind"],
            format=raw["format"],
            doc=raw.get("doc", ""),
            namespaces=raw.get("namespaces", {}),
            record_root=raw.get("record_root", ""),
            iri_doi_path=raw.get("iri", {}).get("doi_path", ""),
            iri_fallback_path=raw.get("iri", {}).get("fallback_path", ""),
            type_path=raw.get("record_type", {}).get("path", ""),
            type_map=raw.get("record_type", {}).get("map", {}),
            type_default=raw.get("record_type", {}).get("default", "OtherOutput"),
            fields=fields,
            agents=raw.get("agents", {}),
            subjects_path=raw.get("subjects", {}).get("path", ""),
            relations=raw.get("relations", {}),
        )


def load_crosswalks(directory: Path | None = None) -> dict[str, Crosswalk]:
    directory = directory or MAPPINGS_DIR
    walks = {}
    for path in sorted(directory.glob("*.yaml")):
        cw = Crosswalk.load(path)
        walks[cw.format] = cw
    return walks


# ---------------------------------------------------------------- mapping


class _Doc:
    """Uniform value access over JSON dicts and XML trees."""

    def __init__(self, crosswalk: Crosswalk, content: str) -> None:
        self.cw = crosswalk
        if crosswalk.kind == "xml":
            self.tree: Any = etree.fromstring(content.encode("utf-8"))
        elif crosswalk.kind == "yaml":
            self.data = yaml.safe_load(content)
        else:
            self.data = json.loads(content)
            if crosswalk.record_root:
                roots = json_path(self.data, crosswalk.record_root)
                self.data = roots[0] if roots else self.data

    def strings(self, path: str, node: Any = None) -> list[str]:
        if not path:
            return []
        if self.cw.kind == "xml":
            base = node if node is not None else self.tree
            values = base.xpath(path, namespaces=self.cw.namespaces)
            out = []
            for v in values:
                if isinstance(v, str):
                    text = v
                elif hasattr(v, "text"):
                    text = v.text or ""
                else:
                    text = str(v)
                if text.strip():
                    out.append(text.strip())
            return out
        return json_path_strings(node if node is not None else self.data, path)

    def nodes(self, path: str) -> list[Any]:
        if not path:
            return []
        if self.cw.kind == "xml":
            return list(self.tree.xpath(path, namespaces=self.cw.namespaces))
        return [n for n in json_path(self.data, path) if isinstance(n, dict | str)]

    def sub_nodes(self, node: Any, path: str) -> list[Any]:
        if not path or isinstance(node, str):
            return []
        if self.cw.kind == "xml":
            return list(node.xpath(path, namespaces=self.cw.namespaces))
        return [n for n in json_path(node, path) if isinstance(n, dict | str)]

    def node_strings(self, node: Any, path: str) -> list[str]:
        if isinstance(node, str):
            return [node] if not path else []
        if self.cw.kind == "xml":
            return self.strings(path, node=node)
        return json_path_strings(node, path)


@dataclass
class MappedRecord:
    graph: Graph
    output_iri: URIRef
    source: str
    record_id: str


def _apply_transforms(value: str, transforms: list[str]) -> str | None:
    out: str | None = value
    for name in transforms:
        if out is None:
            return None
        if name == "strip":
            out = out.strip() or None
        elif name == "doi":
            out = ns.normalise_doi(out)
        elif name == "orcid":
            out = ns.normalise_orcid(out)
        elif name == "ror":
            out = ns.normalise_ror(out)
        elif name == "lang":
            out = normalise_lang(out)
        elif name == "html":
            out = strip_html(out)
        elif name == "spdx":
            out = licence_to_spdx(out) or out
        else:
            raise ValueError(f"unknown transform: {name}")
    return out


def map_record(crosswalk: Crosswalk, content: str, source: str, record_id: str) -> MappedRecord | None:
    """Map one raw record into an rdflib Graph under the ontology."""
    doc = _Doc(crosswalk, content)

    dois = [d for v in doc.strings(crosswalk.iri_doi_path) if (d := ns.normalise_doi(v))]
    fallback = doc.strings(crosswalk.iri_fallback_path)
    out_iri = URIRef(
        ns.output_iri(dois[0] if dois else None, fallback_key=(fallback[0] if fallback else record_id))
    )

    g = Graph()
    g.bind("rmkg", RMKG)
    g.bind("skos", SKOS)

    # Type
    type_values = doc.strings(crosswalk.type_path)
    cls = crosswalk.type_default
    for tv in type_values:
        key = tv.strip()
        if key in crosswalk.type_map:
            cls = crosswalk.type_map[key]
            break
        if key.lower() in {k.lower() for k in crosswalk.type_map}:
            cls = next(v for k, v in crosswalk.type_map.items() if k.lower() == key.lower())
            break
    g.add((out_iri, RDF.type, RMKG[cls]))
    if dois:
        g.add((out_iri, RMKG.doi, Literal(dois[0])))

    # Plain fields
    for spec in crosswalk.fields:
        langs = doc.strings(spec.lang_path) if spec.lang_path else []
        lang = normalise_lang(langs[0]) if langs else (spec.lang or None)
        for raw_value in doc.strings(spec.path):
            value = _apply_transforms(raw_value, spec.transforms)
            if value is None:
                continue
            predicate = RMKG[spec.target]
            if spec.is_iri:
                if re.match(r"https?://", value):
                    g.add((out_iri, predicate, URIRef(value)))
                continue
            if spec.datatype == "date":
                normalised = normalise_date(value)
                if normalised is None:
                    continue
                lexical, datatype = normalised
                if spec.target == "publicationYear" and datatype == XSD.date:
                    lexical, datatype = lexical[:4], XSD.gYear
                if spec.target == "dateIssued" and datatype != XSD.date:
                    # Partial dates ("2024", "2024-01") are not xsd:date; keep
                    # the year instead of storing an invalid dateIssued.
                    if g.value(out_iri, RMKG.publicationYear) is None:
                        g.add((out_iri, RMKG.publicationYear, Literal(lexical[:4], datatype=XSD.gYear)))
                    continue
                g.add((out_iri, predicate, Literal(lexical, datatype=datatype)))
            elif lang:
                g.add((out_iri, predicate, Literal(value, lang=lang)))
            else:
                g.add((out_iri, predicate, Literal(value)))

    _map_agents(crosswalk, doc, g, out_iri, record_id)
    _map_subjects(crosswalk, doc, g, out_iri)
    _map_relations(crosswalk, doc, g, out_iri)

    return MappedRecord(graph=g, output_iri=out_iri, source=source, record_id=record_id)


def _map_agents(crosswalk: Crosswalk, doc: _Doc, g: Graph, out_iri: URIRef, record_id: str) -> None:
    spec = crosswalk.agents.get("creators")
    if not spec:
        return
    for node in doc.nodes(spec["path"]):
        names = doc.node_strings(node, spec.get("name", ""))
        givens = doc.node_strings(node, spec.get("given", ""))
        families = doc.node_strings(node, spec.get("family", ""))
        orcids = [o for v in doc.node_strings(node, spec.get("orcid", "")) if (o := ns.normalise_orcid(v))]
        display = names[0] if names else " ".join([p for p in [*givens[:1], *families[:1]] if p])
        if not display and not orcids:
            continue
        given, family = (givens[0] if givens else None), (families[0] if families else None)
        if (given is None or family is None) and display:
            s_given, s_family = split_name(display)
            given, family = given or s_given, family or s_family

        p_iri = URIRef(ns.person_iri(orcids[0] if orcids else None, name=display, context=record_id))
        g.add((out_iri, RMKG.creator, p_iri))
        g.add((p_iri, RDF.type, RMKG.Person))
        if display:
            g.add((p_iri, RMKG.name, Literal(_display_name(display))))
        if orcids:
            g.add((p_iri, RMKG.orcid, Literal(orcids[0])))
        if given:
            g.add((p_iri, RMKG.givenName, Literal(given)))
        if family:
            g.add((p_iri, RMKG.familyName, Literal(family)))

        aff = spec.get("affiliations")
        if aff:
            for aff_node in doc.sub_nodes(node, aff["path"]):
                aname = [
                    a
                    for a in doc.node_strings(aff_node, aff.get("name", ""))
                    if not _looks_like_identifier(a)
                ]
                rors = [
                    r for v in doc.node_strings(aff_node, aff.get("ror", "")) if (r := ns.normalise_ror(v))
                ]
                if not aname and not rors:
                    continue
                o_iri = URIRef(ns.org_iri(rors[0] if rors else None, name=aname[0] if aname else None))
                g.add((p_iri, RMKG.affiliation, o_iri))
                g.add((o_iri, RDF.type, RMKG.Organization))
                if aname:
                    g.add((o_iri, RMKG.name, Literal(aname[0])))
                if rors:
                    g.add((o_iri, RMKG.ror, Literal(rors[0])))


def _looks_like_identifier(value: str) -> bool:
    """Zenodo's DataCite export sometimes puts the creator's ORCID into the
    affiliation slot; such values are not organisation names."""
    text = value.strip()
    return bool(ns.normalise_orcid(text) and len(text) <= 40) or bool(re.fullmatch(r"https?://\S+", text))


def _display_name(name: str) -> str:
    if "," in name:
        family, _, given = name.partition(",")
        if given.strip():
            return f"{given.strip()} {family.strip()}"
    return name.strip()


def _map_subjects(crosswalk: Crosswalk, doc: _Doc, g: Graph, out_iri: URIRef) -> None:
    raw_labels = doc.strings(crosswalk.subjects_path)
    labels: list[str] = []
    for raw in raw_labels:
        # schema.org keywords are often one comma-separated string.
        labels.extend(raw.split(",") if "," in raw else [raw])
    for label in labels:
        text = label.strip()
        if not text:
            continue
        canonical = ns.subject_label(text)
        if not canonical:
            continue
        s_iri = URIRef(ns.subject_iri(None, text))
        g.add((out_iri, RMKG.about, s_iri))
        g.add((s_iri, RDF.type, SKOS.Concept))
        # One prefLabel per concept no matter how many records/sources merge
        # into it (SKOS: at most one prefLabel per language); the surface
        # forms are kept as altLabels.
        g.add((s_iri, SKOS.prefLabel, Literal(canonical, lang="en")))
        if text != canonical:
            g.add((s_iri, SKOS.altLabel, Literal(text)))


def _map_relations(crosswalk: Crosswalk, doc: _Doc, g: Graph, out_iri: URIRef) -> None:
    rel = crosswalk.relations
    if not rel:
        return
    rel_map: dict[str, str] = rel.get("map", {})
    fixed: str | None = rel.get("fixed")
    skip_patterns = [re.compile(p) for p in rel.get("skip_url_patterns", [])]
    for node in doc.nodes(rel["path"]):
        if fixed:
            target_prop = fixed
            values = doc.node_strings(node, rel.get("value_key", ""))
        else:
            rtypes = doc.node_strings(node, rel.get("type_key", ""))
            values = doc.node_strings(node, rel.get("value_key", ""))
            if not rtypes or not values:
                continue
            maybe = rel_map.get(rtypes[0])
            if maybe is None:
                continue
            target_prop = maybe
        if not values:
            continue
        value = values[0]
        if any(p.search(value) for p in skip_patterns):
            continue
        doi = ns.normalise_doi(value)
        if doi:
            target = URIRef(ns.output_iri(doi))
        elif re.match(r"https?://", value):
            target = URIRef(ns.output_iri(None, fallback_key=value.rstrip("/")))
        else:
            continue
        g.add((out_iri, RMKG[target_prop], target))
