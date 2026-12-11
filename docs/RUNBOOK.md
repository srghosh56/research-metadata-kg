# Runbook

Signals: Prometheus alerts (`deploy/prometheus/alerts.yml`, unit-tested with
`promtool test rules deploy/prometheus/alerts_test.yml`), the Grafana dashboard
"Research Metadata KG — pipeline and API", Jaeger traces (service `rmkg-api`), JSON logs with `run_id`,
and the operational store (`kg harvest status`, `GET /runs`, `GET /quality`, `GET /anomalies`).

Every pipeline command is idempotent: re-running after a fix is always safe (docs/ORCHESTRATION.md).

---

## Drill 1 — a source starts failing

**Alerts:** `PipelineHarvestFailures` (failed records in the latest harvest) or `PipelineStale` (no completed
harvest/load for two days).

1. Identify the source and the error:
   `uv run kg harvest status` (marks per source), `GET /runs?stage=harvest`, and the run's JSON log
   (`data/runs/<run_id>_<source>.json` lists per-record errors).
2. Classify:
   - **HTTP 429 / 5xx** — the client already retries with backoff and honours `Retry-After`. Persistent 429
     means our rate is above the provider's limit: lower `rate_limit_per_second` for the source in
     `config.yaml` (Zenodo publishes 30 requests/minute; D-003).
   - **OAI `badResumptionToken`** — the token expired mid-harvest (Zenodo tokens live minutes). The harvester
     restarts the window once; repeated expiry means requests are too slow — check the rate limit and
     network latency.
   - **Parse errors on specific records** — upstream sent malformed XML/JSON; the record is counted as
     failed and skipped, the run continues. Save the raw payload (content-addressed under `data/raw/`) for
     the bug report.
3. Re-run the harvest for that source (`kg harvest run --source <name>`). The high-water mark only
   advanced if the previous run finished, so nothing was skipped.
4. Verify: the alert clears after the next scrape; `rmkg_harvest_records{outcome="failed"}` is 0.

**Drill exercise:** set `rate_limit_per_second: 5` for Zenodo in a scratch config and run a harvest with a
small slice — observe retries and 429 handling in the logs, then restore the setting.

---

## Drill 2 — quality drops after an upstream change

**Alerts:** `QualityDrop`, `QuarantineSpike`, `AnomalyDetected`.

This is the "renamed field" failure: volume looks normal, nothing errors, but a field silently disappears.
The anomaly evaluation injects exactly this incident (licence field renamed, description dropped) and the
robust z-score detector flags it in the first affected week (RESULTS.md, anomaly detection).

1. Find which dimension moved: `GET /quality` (per-source score and top SHACL messages) and `GET /anomalies`
   (flagged weeks with per-field coverage).
2. Compare a recent raw record with an older one of the same source (`data/raw/<source>/records/`): did a
   field move or get renamed (e.g. `rightsList` → `rights`)?
3. Fix the crosswalk in `mappings/<format>.yaml` and add a mapping test with the new shape.
4. Re-run `kg pipeline run --skip-harvest`. The mapper version in each mapped file's header changes, so
   *every* record of that format is re-mapped (D-011), the quarantine is rebuilt, and quality recovers
   without re-harvesting.
5. Verify: quality score back within its usual band; quarantined count back to its baseline.

**Drill exercise:** comment out the licence field in `mappings/datacite_json.yaml`, run the fixture pipeline
(`kg pipeline fixtures`), observe the licence warnings and quality drop in `GET /quality`; restore.

---

## Drill 3 — API errors or slow SPARQL

**Alerts:** `ApiErrorRate` (5xx above 5% for 10 minutes), `SparqlRejectionsHigh` (timeouts/engine errors).

1. Grafana: which route and status? SPARQL latency p95 rising?
2. Jaeger: open a slow trace of `rmkg-api`. Spans show where time goes:
   `POST /ask` → `agent.ask` → `agent.generate` (LLM) → `agent.execute` → `sparql.query`. A long
   `sparql.query` span with the query text attribute identifies the offending query.
3. Typical causes and actions:
   - **Expensive analytical queries** (large GROUP BY over the union graph — e.g. co-author pairs) hitting
     the 20 s timeout: route such workloads to the read replica (`qlever` profile, docs/STORES.md) or
     tighten `MAX_ROWS`/timeouts.
   - **LLM endpoint failures** (`/ask` slow or erroring): the agent absorbs endpoint errors and counts them
     (`llm_errors` in the response); check the model server and `LLM_BASE_URL`.
   - **Store unavailable** (`/ready` returns 503): the embedded store is opened read-only by the API —
     if the pipeline is writing at the same time, restart the API after the load finishes, or serve a
     dump from the Oxigraph server profile (D-012).
4. Verify: 5xx rate back to zero; p95 latency back to baseline.

**Drill exercise:** send `POST /sparql` with a deliberately heavy query
(`SELECT ?a ?b (COUNT(*) AS ?n) WHERE { ?o rmkg:creator ?a , ?b } GROUP BY ?a ?b`) a few times; watch
`rmkg_sparql_errors_total{reason="timeout"}` rise and find the query in Jaeger.
