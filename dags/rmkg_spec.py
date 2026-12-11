"""Pipeline DAG specification, independent of Airflow so it can be tested
without it. `rmkg_pipeline.py` turns it into Airflow DAGs.

Every task calls the `kg` CLI, and every CLI command is idempotent, so retries
and backfills re-run safely (docs/ORCHESTRATION.md explains where that would
break if it were not).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

SOURCES = {
    # source key -> harvest command and schedule (cron)
    "zenodo": {"harvest": "kg harvest run --source zenodo", "schedule": "0 2 * * *"},
    "datacite": {"harvest": "kg harvest run --source datacite", "schedule": "0 4 * * *"},
    "web": {"harvest": "kg harvest run --source web", "schedule": "0 5 * * 0"},
}

# Tasks that write the SPARQL store share a one-slot pool: the embedded store
# allows a single writer process (docs/DECISIONS.md D-012).
STORE_POOL = "rmkg_store_writer"


@dataclass(frozen=True)
class Stage:
    task_id: str
    command: str
    timeout_minutes: int
    retries: int = 2
    writes_store: bool = False
    upstream: tuple[str, ...] = field(default_factory=tuple)


def stages_for(source: str) -> list[Stage]:
    # RMKG_HARVEST_COMMAND replaces the live harvest, e.g. with recorded data in CI
    harvest = os.environ.get("RMKG_HARVEST_COMMAND") or SOURCES[source]["harvest"]
    return [
        Stage("harvest", harvest, timeout_minutes=180, retries=3),
        Stage("map", "kg pipeline run --stages map", 60, upstream=("harvest",)),
        Stage("link", "kg pipeline run --stages link", 60, upstream=("map",)),
        Stage("validate", "kg pipeline run --stages validate", 60, upstream=("link",)),
        Stage("load", "kg pipeline run --stages load", 60, writes_store=True, upstream=("validate",)),
        Stage("reason", "kg pipeline run --stages reason", 90, writes_store=True, upstream=("load",)),
        Stage("index", "kg index run", 90, upstream=("reason",)),
        Stage("project", "kg project run", 60, upstream=("reason",)),
        Stage(
            "quality_report",
            "kg eval report --sections harvest,pipeline,quality --out data/reports/quality_{{ ds }}.md",
            15,
            upstream=("index", "project"),
        ),
        Stage("anomaly_check", "kg anomalies run", 30, upstream=("quality_report",)),
    ]
