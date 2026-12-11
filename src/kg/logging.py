"""Structured JSON logging with run IDs, on the standard library only."""

from __future__ import annotations

import contextvars
import datetime as dt
import json
import logging
import sys
import uuid
from typing import Any

_run_id: contextvars.ContextVar[str] = contextvars.ContextVar("run_id", default="")


def new_run_id() -> str:
    run_id = uuid.uuid4().hex[:12]
    _run_id.set(run_id)
    return run_id


def current_run_id() -> str:
    return _run_id.get()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": dt.datetime.now(dt.UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if run_id := _run_id.get():
            payload["run_id"] = run_id
        extra = getattr(record, "ctx", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info and record.exc_info[0] is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # Request URLs (with paging tokens) at INFO drown the pipeline's own logs.
    for noisy in ("httpx", "httpcore", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.LoggerAdapter[logging.Logger]:
    return _CtxAdapter(logging.getLogger(name), {})


class _CtxAdapter(logging.LoggerAdapter[logging.Logger]):
    """Lets call sites pass structured context: log.info("msg", key=value)."""

    def process(self, msg: Any, kwargs: Any) -> tuple[Any, Any]:
        allowed = {"exc_info", "stack_info", "stacklevel"}
        ctx = {k: v for k, v in kwargs.items() if k not in allowed}
        passthrough = {k: v for k, v in kwargs.items() if k in allowed}
        passthrough["extra"] = {"ctx": ctx}
        return msg, passthrough
