"""LLM access: one OpenAI-compatible client, every response cached on disk.

The cache key is a hash of (model, messages, parameters), so evaluations are
reproducible and re-running them costs no calls. `MockLLM` is deterministic
and used by tests and CI.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from kg.logging import get_logger
from kg.settings import data_dir, load_config, load_env

log = get_logger(__name__)

Message = dict[str, str]


@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached: bool = False
    latency_seconds: float = 0.0


@dataclass
class UsageMeter:
    calls: int = 0
    cached_calls: int = 0
    latency_seconds: float = 0.0  # original latency of every call, cached ones included
    errors: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    by_call: list[dict[str, Any]] = field(default_factory=list)

    def record(self, result: LLMResult, purpose: str) -> None:
        self.calls += 1
        self.cached_calls += int(result.cached)
        self.latency_seconds += result.latency_seconds
        self.prompt_tokens += result.prompt_tokens
        self.completion_tokens += result.completion_tokens
        self.by_call.append({"purpose": purpose, "cached": result.cached, "tokens": result.prompt_tokens})


class LLM(Protocol):
    model: str

    def complete(
        self, messages: list[Message], *, temperature: float = 0.0, json_mode: bool = False, purpose: str = ""
    ) -> LLMResult: ...


def cache_key(model: str, messages: list[Message], params: dict[str, Any]) -> str:
    blob = json.dumps({"model": model, "messages": messages, "params": params}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


class DiskCache:
    def __init__(self, directory: Path | None = None) -> None:
        cfg = load_config().section("llm")
        self.dir = directory or data_dir(*Path(str(cfg.get("cache_dir", "data/llm_cache"))).parts[1:])
        self.dir.mkdir(parents=True, exist_ok=True)

    def get(self, key: str) -> dict[str, Any] | None:
        path = self.dir / key[:2] / f"{key}.json"
        if path.exists():
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            return data
        return None

    def put(self, key: str, value: dict[str, Any]) -> None:
        path = self.dir / key[:2] / f"{key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


class OpenAICompatLLM:
    """Any OpenAI-compatible endpoint (Ollama, vLLM, hosted APIs)."""

    def __init__(self, model: str | None = None, cache: DiskCache | None = None) -> None:
        from openai import OpenAI

        env = load_env()
        cfg = load_config().section("llm")
        self.cfg = cfg
        self.client = OpenAI(
            base_url=env.llm_base_url or None,
            api_key=env.llm_api_key or "not-needed",
            timeout=float(cfg.get("request_timeout_seconds", 180)),
        )
        self.cache = cache or DiskCache()
        self.model = model or self._resolve_model(env.llm_model, list(cfg.get("model_fallbacks", [])))
        self.max_tokens = int(cfg.get("max_output_tokens", 2000))

    def _resolve_model(self, configured: str, fallbacks: list[str]) -> str:
        """Use the configured model if served, else the first served fallback."""
        try:
            served = {m.id for m in self.client.models.list()}
        except Exception as exc:  # endpoint without /models: trust configuration
            log.warning("could not list models", error=str(exc))
            return configured
        if configured in served:
            return configured
        for candidate in fallbacks:
            if candidate in served:
                log.warning("model not served; using fallback", configured=configured, model=candidate)
                return candidate
        return configured

    def complete(
        self, messages: list[Message], *, temperature: float = 0.0, json_mode: bool = False, purpose: str = ""
    ) -> LLMResult:
        params: dict[str, Any] = {
            "temperature": temperature,
            "max_tokens": self.max_tokens,
            "json": json_mode,
        }
        key = cache_key(self.model, messages, params)
        if (hit := self.cache.get(key)) is not None:
            return LLMResult(
                text=hit["text"],
                model=self.model,
                prompt_tokens=hit.get("prompt_tokens", 0),
                completion_tokens=hit.get("completion_tokens", 0),
                cached=True,
                # the latency the call took when it was made, so evaluations
                # replayed from the cache still report model latency
                latency_seconds=float(hit.get("latency_seconds", 0.0)),
            )
        start = time.perf_counter()
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": self.max_tokens,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        response = self.client.chat.completions.create(**kwargs)
        latency = time.perf_counter() - start
        text = response.choices[0].message.content or ""
        usage = response.usage
        result = LLMResult(
            text=text,
            model=self.model,
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            latency_seconds=latency,
        )
        self.cache.put(
            key,
            {
                "text": text,
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                "latency_seconds": latency,
                "purpose": purpose,
            },
        )
        return result


class MockLLM:
    """Deterministic stand-in. A `responder` maps the last user message to a
    reply; the default echoes structured placeholders that the agent can
    parse, so the whole pipeline runs offline."""

    model = "mock-llm"

    def __init__(self, responder: Callable[[list[Message]], str] | None = None) -> None:
        self.responder = responder or _default_mock_reply
        self.calls: list[list[Message]] = []

    def complete(
        self, messages: list[Message], *, temperature: float = 0.0, json_mode: bool = False, purpose: str = ""
    ) -> LLMResult:
        self.calls.append(messages)
        text = self.responder(messages)
        tokens = sum(len(m["content"].split()) for m in messages)
        return LLMResult(
            text=text, model=self.model, prompt_tokens=tokens, completion_tokens=len(text.split())
        )


def _default_mock_reply(messages: list[Message]) -> str:
    """Return the first ```sparql block from the prompt's examples if any,
    otherwise a minimal valid query; answers echo the result rows."""
    last = messages[-1]["content"]
    if "Return JSON with keys" in last and "sparql" in last:
        match = re.search(r"```sparql\n(.*?)```", last, re.S)
        query = match.group(1).strip() if match else "SELECT ?s WHERE { ?s ?p ?o } LIMIT 5"
        return json.dumps({"sparql": query, "reasoning": "mock"})
    if "Classify the request" in last:
        return json.dumps({"intent": "sparql"})
    return "Mock answer based on the rows above."


def safe_complete(
    llm: LLM,
    messages: list[Message],
    meter: UsageMeter | None = None,
    *,
    json_mode: bool = False,
    purpose: str = "",
) -> LLMResult | None:
    """Call the model; endpoint failures (timeouts, 5xx such as a local model
    aborting on repetition) return None and are counted, never raised."""
    try:
        result = llm.complete(messages, temperature=0.0, json_mode=json_mode, purpose=purpose)
    except Exception as exc:
        if meter is not None:
            meter.errors += 1
        log.warning("llm call failed", purpose=purpose, error=str(exc)[:200])
        return None
    if meter is not None:
        meter.record(result, purpose)
    return result


def get_llm(mock: bool | None = None) -> LLM:
    cfg = load_config().section("llm")
    use_mock = bool(cfg.get("mock", False)) if mock is None else mock
    if use_mock:
        return MockLLM()
    return OpenAICompatLLM()


def extract_json(text: str) -> dict[str, Any]:
    """Parse the first JSON object in a model reply (tolerates prose/fences)."""
    text = text.strip()
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else None
    if candidate is None:
        start = text.find("{")
        end = text.rfind("}")
        candidate = text[start : end + 1] if start >= 0 and end > start else ""
    try:
        value = json.loads(candidate)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        return {}
