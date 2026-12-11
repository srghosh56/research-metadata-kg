"""Polite async HTTP client shared by all harvesters.

Politeness measures, applied to every request:
- a User-Agent naming the project and CONTACT_EMAIL;
- a token-bucket rate limit per source;
- retries with exponential backoff and jitter on 429 and 5xx
  (honouring Retry-After when present);
- conditional requests with stored ETag / Last-Modified validators;
- raw responses cached on disk by content hash.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_random_exponential,
)

from kg.logging import get_logger
from kg.settings import Config, data_dir, load_config, load_env

log = get_logger(__name__)


class TokenBucket:
    """Classic token bucket: `rate` requests per second, burst of `capacity`."""

    def __init__(self, rate: float, capacity: float | None = None) -> None:
        self.rate = rate
        self.capacity = capacity if capacity is not None else max(1.0, rate)
        self._tokens = self.capacity
        self._last = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = time.monotonic()
                self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.rate)
                self._last = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
                await asyncio.sleep((1.0 - self._tokens) / self.rate)


class RetryableStatus(Exception):
    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        super().__init__(f"HTTP {response.status_code} from {response.request.url}")


def _is_retryable(exc: BaseException) -> bool:
    return isinstance(exc, RetryableStatus | httpx.TransportError)


class RawCache:
    """Content-addressed store for raw responses: data/raw/<source>/<hash>.<ext>.

    An index file maps (url, params) keys to validators (ETag/Last-Modified)
    and the latest content hash, enabling conditional requests.
    """

    def __init__(self, source: str, base: Path | None = None) -> None:
        self.dir = (base or data_dir("raw")) / source
        self.dir.mkdir(parents=True, exist_ok=True)
        self._index_path = self.dir / "_index.json"
        self._index: dict[str, dict[str, str]] = {}
        if self._index_path.exists():
            self._index = json.loads(self._index_path.read_text(encoding="utf-8"))

    @staticmethod
    def request_key(url: str, params: dict[str, Any] | None) -> str:
        blob = url + "?" + json.dumps(params or {}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def store(self, url: str, params: dict[str, Any] | None, response: httpx.Response) -> str:
        content_hash = hashlib.sha256(response.content).hexdigest()
        path = self.dir / f"{content_hash}.bin"
        if not path.exists():
            path.write_bytes(response.content)
        entry: dict[str, str] = {"hash": content_hash}
        if etag := response.headers.get("etag"):
            entry["etag"] = etag
        if lm := response.headers.get("last-modified"):
            entry["last_modified"] = lm
        self._index[self.request_key(url, params)] = entry
        self._index_path.write_text(json.dumps(self._index, indent=0), encoding="utf-8")
        return content_hash

    def validators(self, url: str, params: dict[str, Any] | None) -> dict[str, str]:
        entry = self._index.get(self.request_key(url, params), {})
        headers: dict[str, str] = {}
        if "etag" in entry:
            headers["If-None-Match"] = entry["etag"]
        if "last_modified" in entry:
            headers["If-Modified-Since"] = entry["last_modified"]
        return headers

    def cached_body(self, url: str, params: dict[str, Any] | None) -> bytes | None:
        entry = self._index.get(self.request_key(url, params))
        if entry:
            path = self.dir / f"{entry['hash']}.bin"
            if path.exists():
                return path.read_bytes()
        return None


class PoliteClient:
    """All harvester traffic goes through one of these, one per source."""

    def __init__(
        self,
        source: str,
        rate_limit_per_second: float = 1.0,
        config: Config | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        cfg = config or load_config()
        harvest_cfg = cfg.section("harvest")
        self.source = source
        self.bucket = TokenBucket(rate_limit_per_second)
        self.cache = RawCache(source)
        self.max_retries = int(harvest_cfg.get("max_retries", 5))
        self.backoff_max = float(harvest_cfg.get("backoff_max_seconds", 60.0))
        timeout = float(harvest_cfg.get("request_timeout_seconds", 30))
        headers = {"User-Agent": cfg.user_agent(load_env())}
        self._client = client or httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True)
        self._owns_client = client is None

    async def get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        conditional: bool = True,
    ) -> httpx.Response | None:
        """GET with politeness. Returns None when 304 Not Modified (use
        `cached_body` for the stored copy) or 404/410 (gone)."""
        request_headers = dict(headers or {})
        if conditional:
            request_headers.update(self.cache.validators(url, params))

        async for attempt in AsyncRetrying(
            retry=retry_if_exception(_is_retryable),
            stop=stop_after_attempt(self.max_retries),
            wait=wait_random_exponential(multiplier=1.0, max=self.backoff_max),
            reraise=True,
        ):
            with attempt:
                await self.bucket.acquire()
                response = await self._client.get(url, params=params, headers=request_headers)
                if response.status_code == 304:
                    return None
                if response.status_code in (404, 410):
                    return None
                if response.status_code == 429 or response.status_code >= 500:
                    retry_after = response.headers.get("retry-after")
                    if retry_after and retry_after.isdigit():
                        await asyncio.sleep(min(float(retry_after), self.backoff_max))
                    raise RetryableStatus(response)
                response.raise_for_status()
                self.cache.store(url, params, response)
                return response
        return None  # unreachable; satisfies the type checker

    def cached_body(self, url: str, params: dict[str, Any] | None = None) -> bytes | None:
        return self.cache.cached_body(url, params)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
