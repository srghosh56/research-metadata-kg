"""Airflow DAGs: one per source, built from rmkg_spec.

harvest → map → link → validate → load → reason → (index, project) → quality_report → anomaly_check
"""

from __future__ import annotations

import datetime as dt
import os
import sys

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

sys.path.insert(0, os.path.dirname(__file__))
from rmkg_spec import SOURCES, STORE_POOL, stages_for

PROJECT_DIR = os.environ.get("RMKG_PROJECT_DIR", "/opt/rmkg")

for source, cfg in SOURCES.items():
    with DAG(
        dag_id=f"rmkg_{source}",
        description=f"Incremental pipeline for the {source} source",
        schedule=cfg["schedule"],
        start_date=dt.datetime(2026, 11, 1, tzinfo=dt.UTC),
        catchup=False,
        max_active_runs=1,
        dagrun_timeout=dt.timedelta(hours=10),
        default_args={
            "retries": 2,
            "retry_delay": dt.timedelta(minutes=5),
            "retry_exponential_backoff": True,
        },
        tags=["rmkg", source],
        doc_md=__doc__,
    ) as dag:
        tasks = {}
        for stage in stages_for(source):
            tasks[stage.task_id] = BashOperator(
                task_id=stage.task_id,
                bash_command=stage.command,
                cwd=PROJECT_DIR,
                retries=stage.retries,
                execution_timeout=dt.timedelta(minutes=stage.timeout_minutes),
                pool=STORE_POOL if stage.writes_store else "default_pool",
            )
        for stage in stages_for(source):
            for upstream in stage.upstream:
                tasks[upstream] >> tasks[stage.task_id]
    globals()[f"rmkg_{source}"] = dag
