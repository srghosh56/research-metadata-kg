"""Authority client tests on recorded fixtures (no network)."""

from __future__ import annotations

import respx

from kg.harvest.http import PoliteClient
from kg.link.authorities import RorClient, WikidataClient

ROR_RESPONSE = {
    "items": [
        {
            "chosen": True,
            "score": 1.0,
            "organization": {
                "id": "https://ror.org/04rrcya72",
                "names": [{"value": "Marine Institute", "types": ["ror_display"]}],
            },
        }
    ]
}

WDQS_RESPONSE = {"results": {"bindings": [{"item": {"value": "http://www.wikidata.org/entity/Q1234567"}}]}}


@respx.mock
async def test_ror_affiliation_match() -> None:
    respx.get(url__startswith="https://api.ror.org/v2/organizations").respond(200, json=ROR_RESPONSE)
    client = RorClient(PoliteClient("ror", 10_000))
    org = await client.match_affiliation("Marine Institute")
    assert org is not None and org["id"] == "https://ror.org/04rrcya72"
    await client.aclose()


@respx.mock
async def test_ror_no_confident_match_returns_none() -> None:
    respx.get(url__startswith="https://api.ror.org/v2/organizations").respond(
        200, json={"items": [{"chosen": False, "score": 0.4, "organization": {"id": "x"}}]}
    )
    client = RorClient(PoliteClient("ror", 10_000))
    assert await client.match_affiliation("Ambiguous Dept") is None
    await client.aclose()


@respx.mock
async def test_wikidata_qid_for_ror() -> None:
    respx.get(url__startswith="https://query.wikidata.org/sparql").respond(200, json=WDQS_RESPONSE)
    client = WikidataClient(PoliteClient("wikidata", 10_000))
    qid = await client.qid_for_ror("04rrcya72")
    assert qid == "http://www.wikidata.org/entity/Q1234567"
    await client.aclose()
