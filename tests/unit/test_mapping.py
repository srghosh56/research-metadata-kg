"""Crosswalk mapper tests: one per source format plus the tricky fields."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import RDF, SKOS, XSD

from kg.map.engine import (
    licence_to_spdx,
    load_crosswalks,
    map_record,
    normalise_date,
    normalise_lang,
    split_name,
)
from kg.ontology.ns import RMKG

CROSSWALKS = load_crosswalks()


def _extract_oai_record(fixture: Path) -> str:
    from lxml import etree

    root = etree.parse(str(fixture)).getroot()
    record = root.find(".//{http://www.openarchives.org/OAI/2.0/}record")
    return etree.tostring(record, encoding="unicode")


# ---------------------------------------------------------------- transforms


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://creativecommons.org/licenses/by/4.0/legalcode", "CC-BY-4.0"),
        ("cc-by-4.0", "CC-BY-4.0"),
        ("CC0-1.0", "CC0-1.0"),
        ("https://spdx.org/licenses/MIT", "MIT"),
        ("MIT", "MIT"),
        ("Apache-2.0", "Apache-2.0"),
        ("some proprietary licence", None),
    ],
)
def test_licence_to_spdx(value: str, expected: str | None) -> None:
    result = licence_to_spdx(value)
    if expected is None:
        assert result is None
    else:
        assert result == f"https://spdx.org/licenses/{expected}"


def test_normalise_date_variants() -> None:
    assert normalise_date("2024-04-15") == ("2024-04-15", XSD.date)
    assert normalise_date("2024") == ("2024", XSD.gYear)
    assert normalise_date("2024-04-15T08:00:00Z") == ("2024-04-15", XSD.date)
    assert normalise_date("not a date") is None


def test_split_name_and_lang() -> None:
    assert split_name("Garcia, Maria") == ("Maria", "Garcia")
    assert split_name("Wei Chen") == ("Wei", "Chen")
    assert normalise_lang("eng") == "en"
    assert normalise_lang("EN-us") == "en-us"
    assert normalise_lang("??") is None


# ---------------------------------------------------------------- per source


def test_map_oai_dc(fixtures_dir: Path) -> None:
    content = _extract_oai_record(fixtures_dir / "oai_page1.xml")
    mapped = map_record(CROSSWALKS["oai_dc"], content, "zenodo_oai:s:oai_dc", "oai:zenodo.example:1001")
    assert mapped is not None
    g = mapped.graph
    out = mapped.output_iri
    assert out == URIRef("https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.1001")
    assert (out, RDF.type, RMKG.Dataset) in g
    assert (out, RMKG.title, Literal("Ocean temperature dataset 2023", lang="en")) in g
    assert (out, RMKG.license, URIRef("https://spdx.org/licenses/CC-BY-4.0")) in g
    assert (out, RMKG.dateIssued, Literal("2024-04-15", datatype=XSD.date)) in g
    # two creators, names split
    creators = list(g.objects(out, RMKG.creator))
    assert len(creators) == 2
    names = {str(o) for o in g.objects(None, RMKG.familyName)}
    assert names == {"Garcia", "Chen"}
    # subject became a SKOS concept
    assert (None, SKOS.prefLabel, Literal("oceanography", lang="en")) in g


def test_map_datacite_json(fixtures_dir: Path) -> None:
    payload = json.loads((fixtures_dir / "datacite_page1.json").read_text())
    item = json.dumps(payload["data"][0])
    mapped = map_record(CROSSWALKS["datacite_json"], item, "datacite", "doi:10.5281/zenodo.1001")
    assert mapped is not None
    g, out = mapped.graph, mapped.output_iri
    assert (out, RDF.type, RMKG.Dataset) in g
    assert (out, RMKG.publicationYear, Literal("2024", datatype=XSD.gYear)) in g
    # ORCID person with ROR affiliation
    garcia = URIRef("https://w3id.org/rmkg/id/person/orcid/0000-0002-1825-0097")
    assert (out, RMKG.creator, garcia) in g
    assert (garcia, RMKG.orcid, Literal("0000-0002-1825-0097")) in g
    org = URIRef("https://w3id.org/rmkg/id/org/ror/04rrcya72")
    assert (garcia, RMKG.affiliation, org) in g
    assert (org, RMKG.ror, Literal("04rrcya72")) in g
    # relations: supplement + references URL
    sw = URIRef("https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.1002")
    assert (out, RMKG.supplementTo, sw) in g
    assert len(list(g.objects(out, RMKG.references))) == 1
    # licence via rightsIdentifier
    assert (out, RMKG.license, URIRef("https://spdx.org/licenses/CC-BY-4.0")) in g


def test_map_schema_jsonld(fixtures_dir: Path) -> None:
    from kg.harvest.web import extract_jsonld

    blocks = extract_jsonld((fixtures_dir / "landing_page.html").read_text())
    mapped = map_record(
        CROSSWALKS["schema_jsonld"],
        json.dumps(blocks),
        "landing_jsonld",
        "https://zenodo.example/records/1001",
    )
    assert mapped is not None
    g, out = mapped.graph, mapped.output_iri
    assert str(out).endswith("10.5281%2Fzenodo.1001")
    assert (out, RDF.type, RMKG.Dataset) in g
    # keywords string split on commas -> two subjects
    assert len(list(g.objects(out, RMKG.about))) == 2
    # creator with ORCID in @id
    garcia = URIRef("https://w3id.org/rmkg/id/person/orcid/0000-0002-1825-0097")
    assert (out, RMKG.creator, garcia) in g


def test_map_codemeta(fixtures_dir: Path) -> None:
    content = (fixtures_dir / "codemeta.json").read_text()
    mapped = map_record(CROSSWALKS["codemeta"], content, "codemeta", "example/wavetool#codemeta.json")
    assert mapped is not None
    g, out = mapped.graph, mapped.output_iri
    assert (out, RDF.type, RMKG.Software) in g
    assert (out, RMKG.version, Literal("2.1.0")) in g
    assert (out, RMKG.license, URIRef("https://spdx.org/licenses/MIT")) in g
    # softwareRequirements -> dependsOn edges (2 repos)
    assert len(list(g.objects(out, RMKG.dependsOn))) == 2


def test_map_cff() -> None:
    content = """\
cff-version: 1.2.0
title: wavetool
type: software
version: 2.1.0
license: MIT
doi: 10.5281/zenodo.1002
date-released: 2024-04-10
abstract: Spectral analysis toolkit.
keywords:
  - oceanography
  - signal processing
authors:
  - given-names: Wei
    family-names: Chen
    orcid: https://orcid.org/0000-0001-5000-0007
    affiliation: Marine Institute
"""
    mapped = map_record(CROSSWALKS["cff"], content, "codemeta", "example/wavetool#CITATION.cff")
    assert mapped is not None
    g, out = mapped.graph, mapped.output_iri
    assert (out, RDF.type, RMKG.Software) in g
    assert (out, RMKG.doi, Literal("10.5281/zenodo.1002")) in g
    chen = URIRef("https://w3id.org/rmkg/id/person/orcid/0000-0001-5000-0007")
    assert (chen, RMKG.givenName, Literal("Wei")) in g
    assert (chen, RMKG.affiliation, None) in g
    assert len(list(g.objects(out, RMKG.about))) == 2


# ---------------------------------------------------------------- tricky fields


def test_creator_without_identifier_gets_stable_local_iri() -> None:
    item = json.dumps({"id": "10.1/x", "attributes": {"doi": "10.1/x", "creators": [{"name": "Chen, Wei"}]}})
    m1 = map_record(CROSSWALKS["datacite_json"], item, "datacite", "doi:10.1/x")
    m2 = map_record(CROSSWALKS["datacite_json"], item, "datacite", "doi:10.1/x")
    assert m1 is not None and m2 is not None
    c1 = next(iter(m1.graph.objects(m1.output_iri, RMKG.creator)))
    c2 = next(iter(m2.graph.objects(m2.output_iri, RMKG.creator)))
    assert c1 == c2  # deterministic
    assert "/person/local/" in str(c1)


def test_missing_dates_and_unknown_licence_are_tolerated() -> None:
    item = json.dumps(
        {
            "id": "10.1/y",
            "attributes": {
                "doi": "10.1/y",
                "titles": [{"title": "No date record"}],
                "rightsList": [{"rightsIdentifier": "Custom internal licence"}],
            },
        }
    )
    mapped = map_record(CROSSWALKS["datacite_json"], item, "datacite", "doi:10.1/y")
    assert mapped is not None
    # unknown licence is not forced into an IRI
    assert list(mapped.graph.objects(mapped.output_iri, RMKG.license)) == []
    assert list(mapped.graph.objects(mapped.output_iri, RMKG.dateIssued)) == []


def test_multilingual_titles_keep_language_tags() -> None:
    item = json.dumps(
        {
            "id": "10.1/z",
            "attributes": {
                "doi": "10.1/z",
                "titles": [{"title": "Meerestemperaturen", "lang": "de"}],
            },
        }
    )
    mapped = map_record(CROSSWALKS["datacite_json"], item, "datacite", "doi:10.1/z")
    assert mapped is not None
    assert (mapped.output_iri, RMKG.title, Literal("Meerestemperaturen", lang="de")) in mapped.graph


def test_partial_issued_date_becomes_publication_year() -> None:
    xml = """<record xmlns="http://www.openarchives.org/OAI/2.0/"><header><identifier>oai:x:1</identifier></header>
<metadata><oai_dc:dc xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/"
 xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title><dc:date>2024-01</dc:date>
<dc:identifier>https://doi.org/10.1/p</dc:identifier></oai_dc:dc></metadata></record>"""
    mapped = map_record(CROSSWALKS["oai_dc"], xml, "s", "oai:x:1")
    assert mapped is not None
    assert list(mapped.graph.objects(mapped.output_iri, RMKG.dateIssued)) == []
    assert (mapped.output_iri, RMKG.publicationYear, Literal("2024", datatype=XSD.gYear)) in mapped.graph
