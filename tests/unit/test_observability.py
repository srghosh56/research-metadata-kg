"""Tracing spans (API → agent nodes → SPARQL) and pipeline metrics."""

from __future__ import annotations

import json
from pathlib import Path

import pyoxigraph as ox
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from kg.agent.graph import GraphAgent
from kg.agent.llm import MockLLM
from kg.load.store import EmbeddedStore
from kg.ops import db
from kg.ops.metrics import PipelineCollector
from kg.ops.telemetry import setup_tracing


def test_agent_and_sparql_spans(tmp_path: Path) -> None:
    exporter = InMemorySpanExporter()
    setup_tracing("rmkg-test", exporter=exporter)
    store = EmbeddedStore(tmp_path / "ox")
    store.store.load(
        (Path(__file__).parents[1] / "fixtures" / "sample_graph.trig").read_bytes(), format=ox.RdfFormat.TRIG
    )

    def reply(messages: list[dict[str, str]]) -> str:
        last = messages[-1]["content"]
        if "Classify the request" in last:
            return json.dumps({"intent": "sparql"})
        if "Return JSON with keys" in last:
            return json.dumps({"sparql": "SELECT ?d WHERE { ?d a rmkg:Dataset }"})
        return "Datasets."

    GraphAgent(store=store, llm=MockLLM(reply)).ask("Which datasets exist?")
    provider = trace.get_tracer_provider()
    provider.force_flush()  # type: ignore[attr-defined]
    names = {s.name for s in exporter.get_finished_spans()}
    assert {"agent.ask", "agent.scope", "agent.generate", "agent.execute", "sparql.query"} <= names
    by_name = {s.name: s for s in exporter.get_finished_spans()}
    assert by_name["sparql.query"].parent is not None  # nested under an agent node


def test_pipeline_collector_reports_latest_runs() -> None:
    db.init_db()
    with db.session_scope() as session:
        session.add(
            db.RunStat(
                run_id="r1",
                source="s1",
                stage="harvest",
                started_at=db.utcnow(),
                finished_at=db.utcnow(),
                counts={"fetched": 7, "new": 3, "failed": 1},
            )
        )
        session.add(db.QualityScore(run_id="r1", source="s1", record_id="a", score=0.8, detail={}))
    families = {f.name: f for f in PipelineCollector().collect()}
    fetched = [
        s
        for s in families["rmkg_harvest_records"].samples
        if s.labels == {"source": "s1", "outcome": "fetched"}
    ]
    assert fetched and fetched[0].value == 7
    assert families["rmkg_quality_score"].samples[0].value == 0.8
