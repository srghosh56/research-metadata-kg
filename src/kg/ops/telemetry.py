"""OpenTelemetry tracing: API → agent nodes → SPARQL.

Tracing is configured once per process. Spans go to an OTLP/HTTP endpoint
(Jaeger in the `monitoring` profile) when OTEL_EXPORTER_OTLP_ENDPOINT is set;
otherwise the API is a no-op tracer and nothing is exported.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

_CONFIGURED = False
tracer = trace.get_tracer("rmkg")


def setup_tracing(service_name: str = "rmkg-api", exporter: SpanExporter | None = None) -> bool:
    """Install a tracer provider. Returns True when spans are exported."""
    global _CONFIGURED
    if _CONFIGURED:
        return True
    if exporter is None:
        if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
            return False
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter()  # reads OTEL_EXPORTER_OTLP_ENDPOINT
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _CONFIGURED = True
    return True


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any]:
    """A span with simple attributes (strings/numbers/bools; long values truncated)."""
    with tracer.start_as_current_span(name) as current:
        for key, value in attributes.items():
            if value is None:
                continue
            if isinstance(value, str) and len(value) > 500:
                value = value[:500] + "…"
            current.set_attribute(f"rmkg.{key}", value)
        yield current
