"""DAG integrity: the spec (always) and the Airflow DagBag (when Airflow is installed, e.g. in CI)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

DAGS = Path(__file__).parents[2] / "dags"
sys.path.insert(0, str(DAGS))

import rmkg_spec  # noqa: E402

ORDER = [
    "harvest",
    "map",
    "link",
    "validate",
    "load",
    "reason",
    "index",
    "project",
    "quality_report",
    "anomaly_check",
]


@pytest.mark.parametrize("source", sorted(rmkg_spec.SOURCES))
def test_spec_is_a_dag_in_pipeline_order(source: str) -> None:
    stages = rmkg_spec.stages_for(source)
    ids = [s.task_id for s in stages]
    assert ids == ORDER
    position = {s: i for i, s in enumerate(ids)}
    for stage in stages:
        for up in stage.upstream:
            assert position[up] < position[stage.task_id], (up, stage.task_id)  # acyclic, forward only
        assert stage.command.startswith("kg ") and stage.timeout_minutes > 0
    assert {s.task_id for s in stages if s.writes_store} == {"load", "reason"}


def test_airflow_dagbag_imports_without_errors() -> None:
    if importlib.util.find_spec("airflow") is None:
        pytest.skip("Airflow not installed in this environment (the CI airflow job runs this)")
    from airflow.models import DagBag

    bag = DagBag(dag_folder=str(DAGS))  # Airflow 3: examples are opt-in via config
    assert not bag.import_errors, bag.import_errors
    assert set(bag.dag_ids) == {f"rmkg_{s}" for s in rmkg_spec.SOURCES}
    for dag_id in bag.dag_ids:
        dag = bag.dags[dag_id]  # parsed DAG; get_dag would need the metadata DB
        assert next(t.task_id for t in dag.topological_sort()) == "harvest"
        assert all(t.retries >= 2 and t.execution_timeout for t in dag.tasks)
