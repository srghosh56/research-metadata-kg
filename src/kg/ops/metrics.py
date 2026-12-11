"""Prometheus metrics for the pipeline, computed from the operational store at
scrape time (so batch runs need no push gateway): records by harvest outcome,
stage durations, validation results, quality per source, anomaly alerts."""

from __future__ import annotations

import json
from collections.abc import Iterator

from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

from kg.ops import db
from kg.settings import data_dir


class PipelineCollector(Collector):
    def collect(self) -> Iterator[GaugeMetricFamily]:
        from sqlalchemy import func

        records = GaugeMetricFamily(
            "rmkg_harvest_records",
            "Records in the latest harvest run per source",
            labels=["source", "outcome"],
        )
        duration = GaugeMetricFamily(
            "rmkg_stage_duration_seconds",
            "Duration of the latest run of each stage",
            labels=["stage", "source"],
        )
        last_run = GaugeMetricFamily(
            "rmkg_stage_last_run_timestamp_seconds",
            "Finish time of the latest run of each stage",
            labels=["stage"],
        )
        validation = GaugeMetricFamily("rmkg_validation_records", "Latest validation run", labels=["result"])
        quality = GaugeMetricFamily("rmkg_quality_score", "Mean quality score, latest run", labels=["source"])
        anomalies = GaugeMetricFamily(
            "rmkg_anomalies", "Weeks flagged by the latest anomaly check", labels=["source"]
        )

        db.init_db()
        with db.session_scope() as session:
            latest: dict[tuple[str, str], db.RunStat] = {}
            for row in session.query(db.RunStat).order_by(db.RunStat.started_at).all():
                latest[(row.stage, row.source)] = row
            for (stage, source), row in latest.items():
                if row.finished_at is not None:
                    duration.add_metric([stage, source], (row.finished_at - row.started_at).total_seconds())
                if stage == "harvest":
                    for outcome in ("fetched", "new", "changed", "unchanged", "deleted", "failed"):
                        records.add_metric([source, outcome], float(row.counts.get(outcome, 0)))
                if stage == "validate":
                    for key in ("checked", "quarantined", "warnings"):
                        validation.add_metric([key], float(row.counts.get(key, 0)))
            for stage in {s for s, _ in latest}:
                finished = [r.finished_at for (s, _), r in latest.items() if s == stage and r.finished_at]
                if finished:
                    last_run.add_metric([stage], max(finished).timestamp())
            run = session.query(db.QualityScore.run_id).order_by(db.QualityScore.created_at.desc()).first()
            if run:
                for source, avg in (
                    session.query(db.QualityScore.source, func.avg(db.QualityScore.score))
                    .filter(db.QualityScore.run_id == run[0])
                    .group_by(db.QualityScore.source)
                ):
                    quality.add_metric([source], float(avg))
        alerts_path = data_dir("eval") / "anomalies_current.json"
        if alerts_path.exists():
            counts: dict[str, int] = {}
            for alert in json.loads(alerts_path.read_text(encoding="utf-8")):
                counts[alert["source"]] = counts.get(alert["source"], 0) + 1
            for source, n in counts.items():
                anomalies.add_metric([source], float(n))
        yield from (records, duration, last_run, validation, quality, anomalies)
