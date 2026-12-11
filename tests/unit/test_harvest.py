"""Harvester tests on recorded fixtures only — no network."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from kg.harvest.base import run_harvester
from kg.harvest.datacite import DataCiteHarvester
from kg.harvest.http import PoliteClient, TokenBucket
from kg.harvest.models import RawRecord
from kg.harvest.oai import OaiError, OaiHarvester
from kg.harvest.web import extract_jsonld
from kg.logging import new_run_id
from kg.ops import db

OAI_URL = "https://zenodo.example/oai2d"
DC_URL = "https://api.datacite.example"


def _client(source: str) -> PoliteClient:
    return PoliteClient(source, rate_limit_per_second=10_000)


async def test_token_bucket_allows_burst_then_waits() -> None:
    bucket = TokenBucket(rate=1000, capacity=2)
    await bucket.acquire()
    await bucket.acquire()  # within capacity: no measurable wait
    await bucket.acquire()  # refills fast at this rate


@respx.mock
async def test_oai_paging_and_deleted_records(fixtures_dir: Path) -> None:
    page1 = (fixtures_dir / "oai_page1.xml").read_bytes()
    page2 = (fixtures_dir / "oai_page2.xml").read_bytes()

    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("resumptionToken") == "tok-1":
            return httpx.Response(200, content=page2)
        assert request.url.params["verb"] == "ListRecords"
        assert request.url.params["metadataPrefix"] == "oai_dc"
        return httpx.Response(200, content=page1)

    respx.get(OAI_URL).mock(side_effect=responder)
    harvester = OaiHarvester("test_oai", OAI_URL, client=_client("test_oai"))
    records = [r async for r in harvester.fetch_since(None)]

    assert [r.record_id for r in records] == [
        "oai:zenodo.example:1001",
        "oai:zenodo.example:1002",
        "oai:zenodo.example:0999",
    ]
    assert records[0].datestamp == "2024-04-20T08:00:00Z"
    assert "Ocean temperature" in records[0].content
    assert records[2].deleted and records[2].content == ""
    assert harvester.next_high_water_mark()  # set after a run


@respx.mock
async def test_oai_no_records_match_is_empty_result(fixtures_dir: Path) -> None:
    respx.get(OAI_URL).respond(200, content=(fixtures_dir / "oai_no_records.xml").read_bytes())
    harvester = OaiHarvester("test_oai", OAI_URL, client=_client("test_oai"))
    assert [r async for r in harvester.fetch_since("2024-05-01T00:00:00Z")] == []


@respx.mock
async def test_oai_other_errors_raise(fixtures_dir: Path) -> None:
    body = (
        (fixtures_dir / "oai_no_records.xml").read_text().replace("noRecordsMatch", "cannotDisseminateFormat")
    )
    respx.get(OAI_URL).respond(200, content=body.encode())
    harvester = OaiHarvester("test_oai", OAI_URL, client=_client("test_oai"))
    with pytest.raises(OaiError, match="cannotDisseminateFormat"):
        _ = [r async for r in harvester.fetch_since(None)]


@respx.mock
async def test_datacite_cursor_paging(fixtures_dir: Path) -> None:
    page1 = (fixtures_dir / "datacite_page1.json").read_bytes()
    page2 = (fixtures_dir / "datacite_page2.json").read_bytes()

    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("page[cursor]") == "tok2":
            return httpx.Response(200, content=page2)
        return httpx.Response(200, content=page1)

    respx.get(url__startswith=DC_URL).mock(side_effect=responder)
    harvester = DataCiteHarvester(
        source="test_dc", base_url=DC_URL, client=_client("test_dc"), client_id=None
    )
    records = [r async for r in harvester.fetch_since("2024-01-01T00:00:00Z")]
    assert [r.record_id for r in records] == ["doi:10.5281/zenodo.1001", "doi:10.5281/zenodo.1002"]
    assert records[0].format == "datacite_json"


@respx.mock
async def test_retry_on_500_then_success(fixtures_dir: Path) -> None:
    calls = {"n": 0}

    def responder(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(500)
        return httpx.Response(200, content=(fixtures_dir / "oai_no_records.xml").read_bytes())

    respx.get(OAI_URL).mock(side_effect=responder)
    harvester = OaiHarvester("test_oai", OAI_URL, client=_client("test_oai"))
    assert [r async for r in harvester.fetch_since(None)] == []
    assert calls["n"] == 2


class StubHarvester:
    """Scripted harvester for orchestrator state tests."""

    source = "stub"

    def __init__(self, records: list[RawRecord]) -> None:
        self.records = records

    async def fetch_since(self, high_water_mark: str | None):  # type: ignore[no-untyped-def]
        for r in self.records:
            yield r

    def next_high_water_mark(self) -> str | None:
        return "2024-06-01T00:00:00Z"

    async def aclose(self) -> None:
        return None


def _rec(record_id: str, content: str, deleted: bool = False) -> RawRecord:
    return RawRecord(source="stub", record_id=record_id, format="oai_dc", content=content, deleted=deleted)


async def test_orchestrator_new_unchanged_changed_deleted() -> None:
    new_run_id()
    first = await run_harvester(StubHarvester([_rec("a", "v1"), _rec("b", "v1")]))  # type: ignore[arg-type]
    assert (first.new, first.changed, first.unchanged) == (2, 0, 0)

    # Same content again: everything is skipped (idempotent).
    second = await run_harvester(StubHarvester([_rec("a", "v1"), _rec("b", "v1")]))  # type: ignore[arg-type]
    assert (second.new, second.changed, second.unchanged) == (0, 0, 2)

    # One change, one deletion.
    third = await run_harvester(StubHarvester([_rec("a", "v2"), _rec("b", "", deleted=True)]))  # type: ignore[arg-type]
    assert (third.changed, third.deleted) == (1, 1)

    with db.session_scope() as session:
        state = session.get(db.HarvestState, "stub")
        assert state is not None and state.high_water_mark == "2024-06-01T00:00:00Z"
        b_state = session.get(db.RecordState, ("stub", "b"))
        assert b_state is not None and b_state.status == "deleted"
        stats_rows = session.query(db.RunStat).filter_by(source="stub").count()
        assert stats_rows == 3


def test_extract_jsonld(fixtures_dir: Path) -> None:
    blocks = extract_jsonld((fixtures_dir / "landing_page.html").read_text())
    assert len(blocks) == 1
    assert blocks[0]["@type"] == "Dataset"
    assert blocks[0]["name"] == "Ocean temperature dataset 2023"
