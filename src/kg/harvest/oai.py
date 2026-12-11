"""OAI-PMH harvester (Zenodo and any other OAI endpoint).

Implements the protocol subset needed for reliable incremental harvesting:
ListRecords with metadataPrefix / set / from / until, resumptionToken paging,
deleted-record headers, and OAI error handling (noRecordsMatch is a normal
empty result; badResumptionToken restarts the current window once).

Protocol reference: https://www.openarchives.org/OAI/openarchivesprotocol.html
"""

from __future__ import annotations

import datetime as dt
from collections.abc import AsyncIterator
from typing import Any

from lxml import etree

from kg.harvest.base import Harvester
from kg.harvest.http import PoliteClient
from kg.harvest.models import RawRecord
from kg.logging import get_logger

log = get_logger(__name__)

OAI_NS = "http://www.openarchives.org/OAI/2.0/"


def _q(tag: str) -> str:
    return f"{{{OAI_NS}}}{tag}"


class OaiError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class OaiHarvester(Harvester):
    def __init__(
        self,
        source: str,
        base_url: str,
        metadata_prefix: str = "oai_dc",
        set_spec: str | None = None,
        client: PoliteClient | None = None,
        rate_limit_per_second: float = 1.0,
    ) -> None:
        self.source = source
        self.base_url = base_url
        self.metadata_prefix = metadata_prefix
        self.set_spec = set_spec
        self.client = client or PoliteClient(source, rate_limit_per_second)
        self._run_started: str | None = None

    def next_high_water_mark(self) -> str | None:
        # OAI datestamps are server-side; use the moment the run started so
        # records changed during the run are re-fetched next time.
        return self._run_started

    async def fetch_since(self, high_water_mark: str | None) -> AsyncIterator[RawRecord]:
        self._run_started = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        params: dict[str, Any] = {"verb": "ListRecords", "metadataPrefix": self.metadata_prefix}
        if self.set_spec:
            params["set"] = self.set_spec
        if high_water_mark:
            params["from"] = high_water_mark

        retried_bad_token = False
        while True:
            response = await self.client.get(self.base_url, params=params, conditional=False)
            if response is None:
                return
            try:
                root = etree.fromstring(response.content)
            except etree.XMLSyntaxError as exc:
                raise OaiError("badXml", str(exc)) from exc

            error = root.find(_q("error"))
            if error is not None:
                code = error.get("code", "unknown")
                if code == "noRecordsMatch":
                    return  # nothing new: a normal outcome for incremental runs
                if code == "badResumptionToken" and not retried_bad_token:
                    # Token expired mid-harvest: restart this window once.
                    log.warning("resumption token expired; restarting window", source=self.source)
                    retried_bad_token = True
                    params = {"verb": "ListRecords", "metadataPrefix": self.metadata_prefix}
                    if self.set_spec:
                        params["set"] = self.set_spec
                    if high_water_mark:
                        params["from"] = high_water_mark
                    continue
                raise OaiError(code, error.text or "")

            list_records = root.find(_q("ListRecords"))
            if list_records is None:
                return

            for record_el in list_records.findall(_q("record")):
                yield self._parse_record(record_el)

            token_el = list_records.find(_q("resumptionToken"))
            token = (token_el.text or "").strip() if token_el is not None else ""
            if not token:
                return
            params = {"verb": "ListRecords", "resumptionToken": token}

    def _parse_record(self, record_el: etree._Element) -> RawRecord:
        header = record_el.find(_q("header"))
        if header is None:
            raise OaiError("badRecord", "record without header")
        identifier = header.findtext(_q("identifier"), default="")
        datestamp = header.findtext(_q("datestamp"))
        deleted = header.get("status") == "deleted"
        content = "" if deleted else etree.tostring(record_el, encoding="unicode")
        return RawRecord(
            source=self.source,
            record_id=identifier,
            format=self.metadata_prefix,
            content=content,
            datestamp=datestamp,
            deleted=deleted,
            url=self.base_url,
        )

    async def aclose(self) -> None:
        await self.client.aclose()
