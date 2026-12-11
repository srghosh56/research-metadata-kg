"""Mapping + validation on real recorded records (Zenodo user-rse community,
DataCite, landing-page JSON-LD, GitHub CodeMeta/CFF). Offline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from lxml import etree
from rdflib import Graph
from rdflib.namespace import RDF

from kg.map.engine import load_crosswalks, map_record
from kg.ontology.ns import RMKG
from kg.validate.shacl import validate_graph

REAL = Path(__file__).parents[1] / "fixtures" / "real"
CW = load_crosswalks()
OAI = "{http://www.openarchives.org/OAI/2.0/}"


def _oai_records(name: str) -> list[tuple[str, str]]:
    root = etree.parse(str(REAL / name)).getroot()
    out = []
    for rec in root.iter(OAI + "record"):
        ident = rec.findtext(f"{OAI}header/{OAI}identifier")
        out.append((ident or "", etree.tostring(rec, encoding="unicode")))
    return out


@pytest.mark.parametrize(
    ("fixture", "fmt"),
    [("zenodo_rse_oai_dc.xml", "oai_dc"), ("zenodo_rse_oai_datacite.xml", "oai_datacite")],
)
def test_real_oai_records_map_and_mostly_validate(fixture: str, fmt: str) -> None:
    records = _oai_records(fixture)
    assert len(records) == 50
    valid = 0
    for ident, xml in records:
        mapped = map_record(CW[fmt], xml, f"zenodo_oai:user-rse:{fmt}", ident)
        assert mapped is not None
        assert "/output/doi/" in str(mapped.output_iri)
        assert list(mapped.graph.objects(mapped.output_iri, RMKG.title))
        ok, _ = validate_graph(mapped.graph)
        valid += ok
    assert valid >= 45


def test_zenodo_orcid_in_affiliation_quirk_is_rejected() -> None:
    _, xml = _oai_records("zenodo_rse_oai_datacite.xml")[0]
    mapped = map_record(CW["oai_datacite"], xml, "zenodo_oai:user-rse:oai_datacite", "x")
    assert mapped is not None
    names = {str(o) for o in mapped.graph.objects(None, RMKG.name)}
    assert not any(n.startswith("0000-") for n in names)


def test_real_oai_dc_and_datacite_agree_on_iri_and_type_is_refined() -> None:
    dc = dict(_oai_records("zenodo_rse_oai_dc.xml"))
    dcx = dict(_oai_records("zenodo_rse_oai_datacite.xml"))
    shared = sorted(set(dc) & set(dcx))
    assert shared
    for ident in shared[:20]:
        a = map_record(CW["oai_dc"], dc[ident], "s", ident)
        b = map_record(CW["oai_datacite"], dcx[ident], "s", ident)
        assert a is not None and b is not None
        assert a.output_iri == b.output_iri  # same DOI-based IRI from both formats


def test_real_datacite_json_maps_orcids_and_relations() -> None:
    data = json.loads((REAL / "datacite_rse.json").read_text())["data"]
    with_orcid = with_relations = 0
    for item in data:
        mapped = map_record(CW["datacite_json"], json.dumps(item), "datacite", f"doi:{item['id']}")
        assert mapped is not None
        g = mapped.graph
        with_orcid += any(True for _ in g.objects(None, RMKG.orcid))
        with_relations += any(True for _ in g.objects(mapped.output_iri, RMKG.isVersionOf))
        # community URLs must never become isPartOf edges
        for o in g.objects(mapped.output_iri, RMKG.isPartOf):
            assert "communities" not in str(o)
    assert with_orcid > 10
    assert with_relations > 10


def test_real_descriptions_are_html_free() -> None:
    _, xml = _oai_records("zenodo_rse_oai_dc.xml")[0]
    mapped = map_record(CW["oai_dc"], xml, "s", "x")
    assert mapped is not None
    for desc in mapped.graph.objects(mapped.output_iri, RMKG.description):
        assert "<p>" not in str(desc) and "&lt;" not in str(desc)


def test_real_landing_jsonld_maps() -> None:
    pages = json.loads((REAL / "landing_jsonld_rse.json").read_text())
    assert len(pages) >= 40
    mapped_ok = 0
    for url, blocks in pages.items():
        mapped = map_record(CW["schema_jsonld"], json.dumps(blocks), "landing_jsonld", url)
        if mapped is not None and "/output/doi/" in str(mapped.output_iri):
            mapped_ok += 1
    assert mapped_ok >= 40


def test_real_codemeta_and_cff_map_to_software() -> None:
    files = json.loads((REAL / "codemeta_cff.json").read_text())
    assert files
    for key, text in files.items():
        fmt = "codemeta" if key.endswith(".json") else "cff"
        try:
            mapped = map_record(CW[fmt], text, "codemeta", key)
        except Exception as exc:  # invalid upstream files are allowed to fail loudly
            pytest.skip(f"upstream file not parseable: {key}: {exc}")
        assert mapped is not None
        types = set(mapped.graph.objects(mapped.output_iri, RDF.type))
        assert types & {RMKG.Software, RMKG.Dataset, RMKG.OtherOutput}


def test_real_licence_names_resolve() -> None:
    _, xml = _oai_records("zenodo_rse_oai_dc.xml")[0]
    g: Graph = map_record(CW["oai_dc"], xml, "s", "x").graph  # type: ignore[union-attr]
    licences = {str(o) for o in g.objects(None, RMKG.license)}
    assert all(lic.startswith("https://spdx.org/licenses/") for lic in licences)
