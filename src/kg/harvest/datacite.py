"""DataCite REST harvester: cursor paging with the `updated` filter.

API reference: https://support.datacite.org/docs/api
Each page is /dois?query=updated:[MARK TO *]&page[cursor]=1&page[size]=N;
the next page comes from links.next. Records are stored one JSON document
per DOI (the JSON:API `data` entry).
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import AsyncIterator
from typing import Any

from kg.harvest.base import Harvester
from kg.harvest.http import PoliteClient
from kg.harvest.models import RawRecord
from kg.logging import get_logger

log = get_logger(__name__)


class DataCiteHarvester(Harvester):
    def __init__(
        self,
        source: str = "datacite",
        base_url: str = "https://api.datacite.org",
        page_size: int = 100,
        query: str | None = None,
        client_id: str | None = None,
        dois: list[str] | None = None,
        known_dois: set[str] | None = None,
        batch_size: int = 50,
        client: PoliteClient | None = None,
        rate_limit_per_second: float = 2.0,
    ) -> None:
        self.source = source
        self.base_url = base_url.rstrip("/")
        self.page_size = page_size
        self.query = query
        self.client_id = client_id  # e.g. "cern.zenodo" to scope to Zenodo DOIs
        # When set, harvest exactly these DOIs (the ones the OAI-PMH harvest
        # found) in batched queries instead of the whole client.
        # DOIs already harvested are re-fetched only if DataCite updated them
        # after the mark; DOIs new to us are fetched regardless of date.
        self.dois = sorted(set(dois)) if dois is not None else None
        self.known_dois = known_dois or set()
        self.batch_size = batch_size
        self.client = client or PoliteClient(source, rate_limit_per_second)
        self._run_started: str | None = None

    def next_high_water_mark(self) -> str | None:
        return self._run_started

    async def fetch_since(self, high_water_mark: str | None) -> AsyncIterator[RawRecord]:
        self._run_started = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        if self.dois is None:
            async for record in self._fetch_query(self.query, high_water_mark):
                yield record
            return
        new = [d for d in self.dois if d not in self.known_dois]
        known = [d for d in self.dois if d in self.known_dois]
        for group, mark in ((new, None), (known, high_water_mark)):
            for start in range(0, len(group), self.batch_size):
                batch = group[start : start + self.batch_size]
                doi_query = "doi:(" + " OR ".join(f'"{d}"' for d in batch) + ")"
                async for record in self._fetch_query(doi_query, mark):
                    yield record

    async def _fetch_query(self, query: str | None, high_water_mark: str | None) -> AsyncIterator[RawRecord]:
        # affiliation=true returns affiliations as objects carrying ROR ids
        # instead of bare name strings.
        params: dict[str, Any] = {
            "page[cursor]": "1",
            "page[size]": str(self.page_size),
            "affiliation": "true",
        }
        query_parts = []
        if query:
            query_parts.append(query)
        if high_water_mark:
            query_parts.append(f"updated:[{high_water_mark} TO *]")
        if query_parts:
            params["query"] = " AND ".join(query_parts)
        if self.client_id:
            params["client-id"] = self.client_id

        url: str | None = f"{self.base_url}/dois"
        page_params: dict[str, Any] | None = params
        while url:
            response = await self.client.get(url, params=page_params, conditional=False)
            if response is None:
                return
            payload = response.json()
            for item in payload.get("data", []):
                doi = str(item.get("id", ""))
                attributes = item.get("attributes", {}) or {}
                yield RawRecord(
                    source=self.source,
                    record_id=f"doi:{doi.lower()}",
                    format="datacite_json",
                    content=json.dumps(item, sort_keys=True, ensure_ascii=False),
                    datestamp=attributes.get("updated"),
                    deleted=False,
                    url=str(response.request.url),
                )
            next_url = (payload.get("links") or {}).get("next")
            if next_url == url:
                return  # defensive: a self-referencing next link must not loop
            url = next_url
            # The next link already carries the cursor. Passing a params dict
            # (even an empty one) would make httpx REPLACE the link's query
            # string, so it must be None from here on.
            page_params = None

    async def aclose(self) -> None:
        await self.client.aclose()
