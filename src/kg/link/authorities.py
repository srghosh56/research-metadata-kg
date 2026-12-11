"""Authority lookup clients: ROR affiliation matching and the ROR->Wikidata bridge.

Not called by the pipeline yet: it links organisations through the ROR IDs the
sources already carry.

All requests go through the PoliteClient (rate limits, retries, caching).
Responses are cached on disk, so re-runs are free and deterministic.
"""

from __future__ import annotations

import json
from typing import Any

from kg.harvest.http import PoliteClient
from kg.logging import get_logger
from kg.settings import load_config

log = get_logger(__name__)


class RorClient:
    """ROR API v2: https://ror.readme.io/v2/docs/rest-api"""

    def __init__(self, client: PoliteClient | None = None) -> None:
        cfg = load_config().authorities.get("ror", {})
        self.base_url = str(cfg.get("base_url", "https://api.ror.org/v2")).rstrip("/")
        self.client = client or PoliteClient("ror", float(cfg.get("rate_limit_per_second", 2.0)))

    async def match_affiliation(self, name: str, min_score: float = 0.9) -> dict[str, Any] | None:
        """ROR's affiliation matcher; returns the chosen organization dict or None."""
        url = f"{self.base_url}/organizations"
        params = {"affiliation": name}
        response = await self.client.get(url, params=params)
        body = response.content if response is not None else self.client.cached_body(url, params)
        if body is None:
            return None
        payload = json.loads(body)
        for item in payload.get("items", []):
            if item.get("chosen") or float(item.get("score", 0)) >= min_score:
                org = item.get("organization", {})
                return org if isinstance(org, dict) else None
        return None

    async def aclose(self) -> None:
        await self.client.aclose()


class WikidataClient:
    """ROR -> Wikidata QID via the public SPARQL endpoint (P6782 = ROR ID)."""

    def __init__(self, client: PoliteClient | None = None) -> None:
        cfg = load_config().authorities.get("wikidata", {})
        self.sparql_url = str(cfg.get("sparql_url", "https://query.wikidata.org/sparql"))
        self.client = client or PoliteClient("wikidata", float(cfg.get("rate_limit_per_second", 0.5)))

    async def qid_for_ror(self, ror_id: str) -> str | None:
        query = f'SELECT ?item WHERE {{ ?item wdt:P6782 "{ror_id}" }} LIMIT 1'
        params = {"query": query, "format": "json"}
        response = await self.client.get(self.sparql_url, params=params)
        body = response.content if response is not None else self.client.cached_body(self.sparql_url, params)
        if body is None:
            return None
        payload = json.loads(body)
        bindings = payload.get("results", {}).get("bindings", [])
        if bindings:
            return str(bindings[0]["item"]["value"])
        return None

    async def aclose(self) -> None:
        await self.client.aclose()
