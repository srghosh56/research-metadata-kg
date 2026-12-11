"""Landing-page JSON-LD and GitHub CodeMeta / CITATION.cff fetchers.

These two sources are not incremental streams: they enrich records that the
OAI-PMH / DataCite harvests already found. `fetch_since` therefore iterates
over a provided list of targets (landing URLs or repository slugs); the
content hash machinery in the orchestrator still skips unchanged payloads.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import AsyncIterator, Iterable

from lxml import html as lxml_html

from kg.harvest.base import Harvester
from kg.harvest.http import PoliteClient
from kg.harvest.models import RawRecord
from kg.logging import get_logger

log = get_logger(__name__)

GITHUB_REPO_RE = re.compile(r"github\.com/([\w.-]+)/([\w.-]+?)(?:\.git|/|$)")


def extract_jsonld(page: bytes | str) -> list[dict[str, object]]:
    """All schema.org JSON-LD objects embedded in an HTML page."""
    tree = lxml_html.fromstring(page)
    blocks: list[dict[str, object]] = []
    for script in tree.xpath('//script[@type="application/ld+json"]'):
        try:
            data = json.loads(script.text or "")
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict):
                blocks.append(item)
    return blocks


class LandingPageHarvester(Harvester):
    """Fetches schema.org JSON-LD from record landing pages."""

    def __init__(
        self,
        urls: Iterable[str],
        source: str = "landing_jsonld",
        client: PoliteClient | None = None,
        rate_limit_per_second: float = 0.5,
    ) -> None:
        self.source = source
        self.urls = list(urls)
        self.client = client or PoliteClient(source, rate_limit_per_second)
        self._run_started: str | None = None

    def next_high_water_mark(self) -> str | None:
        return self._run_started

    async def fetch_since(self, high_water_mark: str | None) -> AsyncIterator[RawRecord]:
        self._run_started = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        for url in self.urls:
            response = await self.client.get(url)
            body = response.content if response is not None else self.client.cached_body(url)
            if body is None:
                continue
            blocks = extract_jsonld(body)
            if not blocks:
                continue
            yield RawRecord(
                source=self.source,
                record_id=url,
                format="schema_jsonld",
                content=json.dumps(blocks, sort_keys=True, ensure_ascii=False),
                url=url,
            )

    async def aclose(self) -> None:
        await self.client.aclose()


class CodeRepoHarvester(Harvester):
    """Fetches codemeta.json and CITATION.cff from GitHub repositories.

    Uses the raw-content endpoints; GITHUB_TOKEN (optional) raises the rate
    limit. Missing files are normal and skipped silently.
    """

    def __init__(
        self,
        repo_urls: Iterable[str],
        source: str = "codemeta",
        files: Iterable[str] = ("codemeta.json", "CITATION.cff"),
        client: PoliteClient | None = None,
        rate_limit_per_second: float = 0.5,
    ) -> None:
        self.source = source
        self.repos = sorted(
            {m.group(1) + "/" + m.group(2) for u in repo_urls if (m := GITHUB_REPO_RE.search(u))}
        )
        self.files = list(files)
        self.client = client or PoliteClient(source, rate_limit_per_second)
        self._run_started: str | None = None

    def next_high_water_mark(self) -> str | None:
        return self._run_started

    async def fetch_since(self, high_water_mark: str | None) -> AsyncIterator[RawRecord]:
        self._run_started = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        # Public raw files need no credentials. GITHUB_TOKEN is reserved for
        # api.github.com calls; sending it to the raw host makes an expired or
        # narrowly scoped token turn public files into 404s.
        headers: dict[str, str] = {}
        for repo in self.repos:
            for filename in self.files:
                for branch in ("HEAD",):
                    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{filename}"
                    response = await self.client.get(url, headers=headers)
                    body = response.content if response is not None else self.client.cached_body(url)
                    if body is None:
                        continue
                    fmt = "codemeta" if filename.endswith(".json") else "cff"
                    yield RawRecord(
                        source=self.source,
                        record_id=f"{repo}#{filename}",
                        format=fmt,
                        content=body.decode("utf-8", errors="replace"),
                        url=url,
                    )
                    break

    async def aclose(self) -> None:
        await self.client.aclose()
