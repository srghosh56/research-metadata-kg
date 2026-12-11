# Orchestration (Airflow)

`dags/rmkg_pipeline.py` defines one DAG per source (`rmkg_zenodo`, `rmkg_datacite`, `rmkg_web`) from the
Airflow-independent specification in `dags/rmkg_spec.py`:

```
harvest → map → link → validate → load → reason ─┬─ index ──┐
                                                 └─ project ┴─ quality_report → anomaly_check
```

- Every task is a `BashOperator` calling the `kg` CLI, so the DAG adds scheduling, retries and logs but no
  logic of its own; the same commands run by hand, in CI and in Airflow.
- Schedules: Zenodo daily 02:00, DataCite daily 04:00 (after Zenodo, because DataCite is harvested for the
  DOIs Zenodo found), web sources weekly.
- Retries: 2–3 with exponential backoff; per-task `execution_timeout`; `max_active_runs=1` per DAG.
- `load` and `reason` share the one-slot pool `rmkg_store_writer`: the embedded store allows one writer
  process, and the pool serialises writers across the three DAGs. Create it once:
  `airflow pools set rmkg_store_writer 1 "single writer for the SPARQL store"`.
- Task-level logs are Airflow's; the pipeline's own JSON logs carry the run id of each CLI invocation.
- Integrity: `tests/unit/test_dags.py` checks the specification everywhere, and loads the DAG files in a
  real Airflow `DagBag` where Airflow is installed (CI job `dags`), verified with Airflow 3.3.2.

Versions: Airflow 3.3.2 (`apache/airflow:3.3.2-python3.12`), imports from `airflow.sdk` and
`airflow.providers.standard.operators.bash` as in the Airflow 3 documentation.

## Tested end to end

CI runs the whole `rmkg_zenodo` DAG in Airflow on every change (`scripts/profile_test.sh airflow`): all ten tasks,
started by the scheduler. `RMKG_HARVEST_COMMAND` replaces the live harvest with recorded data, so that CI does not
query Zenodo. The `project` task needs the `neo4j` profile running.

## Backfill

The harvest is driven by high-water marks, not by Airflow's data intervals, so re-running a past interval
re-runs an *incremental* harvest. To re-harvest history:

```bash
uv run kg harvest status                                    # see marks per source
uv run kg harvest reset-mark "zenodo_oai:user-rse:oai_dc" --to 2025-01-01T00:00:00Z
airflow backfill create --dag-id rmkg_zenodo --from-date 2026-11-01 --to-date 2026-11-07 \
    --reprocess-behavior failed                             # or simply trigger one run
```

Unchanged records are skipped by content hash, so a backfill costs requests but does not duplicate data.

## Idempotency, task by task — and where it would break

| Task | Why re-running is safe | What would break it |
|---|---|---|
| harvest | marks advance only after success; records are upserted by (source, id) and skipped by hash | advancing the mark before the run finishes (records lost on failure) |
| map | one mapped file per record, rewritten only if raw content or mapper version changed | naming outputs by content hash (stale copies were loaded — D-011) |
| link | linkset and pending suggestions are regenerated; human decisions are kept | appending suggestions each run (duplicates in the queue) |
| validate | quarantine is rebuilt from scratch; issues are stored per run id | an append-only quarantine (fixed records would stay quarantined) |
| load | replace = drop + insert per named graph; deletions drop graphs | `INSERT DATA` without dropping (triples accumulate) |
| reason | the inferred graph is replaced, not appended | appending inferences (stale inferences survive data changes) |
| index | full rebuild or diff-driven upsert/delete | indexing by append without deletes |
| project | `MERGE` on `iri` under uniqueness constraints | `CREATE` instead of `MERGE` (duplicate nodes) |
| quality_report / anomaly_check | read-only over stored statistics | — |
