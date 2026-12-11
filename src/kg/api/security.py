"""API keys (hashed) and a per-client rate limiter."""

from __future__ import annotations

import hashlib
import hmac
import threading
import time

from fastapi import Header, HTTPException, Request, status

from kg.settings import load_env


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _allowed_hashes() -> set[str]:
    return {h.strip().lower() for h in load_env().api_key_hashes.split(",") if h.strip()}


def require_api_key(x_api_key: str | None = Header(default=None)) -> str:
    """Write endpoints: the caller's key must hash to one of API_KEY_HASHES.
    Only hashes are configured, so a leaked config never leaks a key."""
    allowed = _allowed_hashes()
    if not allowed:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "write endpoints are disabled (no API keys)")
    if not x_api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing X-API-Key header")
    candidate = hash_key(x_api_key)
    if not any(hmac.compare_digest(candidate, h) for h in allowed):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "invalid API key")
    return candidate[:12]  # reviewer id: a stable, non-secret key fingerprint


class RateLimiter:
    """Token bucket per client address (in-process; fine for one replica)."""

    def __init__(self, rate_per_minute: float, burst: int) -> None:
        self.rate = rate_per_minute / 60.0
        self.burst = float(burst)
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def check(self, client: str) -> bool:
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(client, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens < 1.0:
                self._buckets[client] = (tokens, now)
                return False
            self._buckets[client] = (tokens - 1.0, now)
            return True

    def dependency(self, request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        if not self.check(client):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS, "rate limit exceeded", headers={"Retry-After": "5"}
            )
