#!/usr/bin/env bash
# Start one compose profile, load the offline fixture slice and check that it works.
# Usage: scripts/profile_test.sh core|search|neo4j|qlever|airflow|monitoring|web
set -euo pipefail
PROFILE="${1:?profile}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p data && chmod 777 data
export KG_EMBEDDINGS_MOCK=1

wait_for() { # url [seconds]
  for _ in $(seq 1 "${2:-120}"); do curl -sf -o /dev/null "$1" && return 0; sleep 1; done
  echo "timed out waiting for $1" >&2
  docker compose --profile "$PROFILE" logs --tail 60 >&2
  return 1
}
up() { docker compose --profile "$PROFILE" up -d --build "$@"; }
fixtures() { uv run kg pipeline fixtures > /dev/null; }
publish() { curl -fsS -X PUT -H "Content-Type: application/n-quads" -T "$(uv run kg load dump)" http://localhost:7878/store; }

case "$PROFILE" in
  core)
    up --wait postgres oxigraph
    wait_for "http://localhost:7878"
    export DATABASE_URL=postgresql+psycopg2://kg:kg@localhost:5433/kg
    uv run alembic upgrade head
    fixtures
    publish
    OXIGRAPH_URL=http://localhost:7878 uv run python -c "
from kg.load.store import open_query_store
n = int(open_query_store().query('SELECT (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o } }')[0]['n'])
assert n > 10000, n
print(n, 'triples on the server')"
    ;;
  search)
    up
    wait_for "http://localhost:9200/_cluster/health" 180
    fixtures
    uv run kg index opensearch
    curl -fsS -X POST "http://localhost:9200/rmkg-outputs/_refresh" > /dev/null
    curl -fsS "http://localhost:9200/rmkg-outputs/_count" | python3 -c "import json,sys; n=json.load(sys.stdin)['count']; assert n > 50, n; print(n, 'documents')"
    ;;
  neo4j)
    up
    wait_for "http://localhost:7474" 120
    fixtures
    uv run kg project run
    uv run kg project compare
    ;;
  qlever)
    fixtures
    mkdir -p data/qlever && cp "$(uv run kg load dump)" data/qlever/rmkg.nq && chmod -R 777 data/qlever
    docker compose --profile qlever run --rm qlever -c "qlever-index -i rmkg -F nq -f rmkg.nq"
    up
    wait_for "http://localhost:7001/?query=ASK%20%7B%7D" 60
    uv run kg load compare-replica --repeats 1
    ;;
  airflow)
    # run one whole DAG, with the recorded fixtures in place of the live harvest
    export RMKG_HARVEST_COMMAND="kg pipeline fixtures"
    docker compose --profile neo4j up -d
    up
    wait_for "http://localhost:7474" 120
    wait_for "http://localhost:8080/api/v2/monitor/health" 240
    af() { docker compose exec -T airflow airflow "$@"; }
    af dags reserialize
    af dags list | tee /tmp/dags.txt
    for dag in rmkg_zenodo rmkg_datacite rmkg_web; do grep -q "$dag" /tmp/dags.txt; done
    af pools set rmkg_store_writer 1 "single writer for the SPARQL store"
    af dags unpause rmkg_zenodo
    # unpausing already schedules the latest interval; that run is the one checked
    sql() { docker compose exec -T postgres psql -U kg -d airflow "$@"; }
    state=""
    for _ in $(seq 1 60); do
      state="$(sql -tAc "select state from dag_run where dag_id='rmkg_zenodo' order by id limit 1")"
      retrying="$(sql -tAc "select count(*) from task_instance where dag_id='rmkg_zenodo' and state in ('failed','up_for_retry')")"
      case "$state" in success|failed) break ;; esac
      [ "$retrying" = 0 ] || break
      sleep 10
    done
    sql -c "select run_id, state from dag_run"
    sql -c "select run_id, task_id, state, try_number, round(duration) as seconds from task_instance where dag_id='rmkg_zenodo' order by run_id, start_date"
    if [ "$state" != success ]; then
      docker compose exec -T airflow bash -c 'find /opt/airflow/logs -name "*.log" -path "*rmkg_zenodo*" -printf "%T@ %p\n" | sort -n | tail -2 | cut -d" " -f2- | while read -r f; do echo "== $f"; tail -c 4000 "$f"; done' >&2
      docker compose logs --tail 60 airflow >&2
      exit 1
    fi
    ;;
  monitoring)
    up
    wait_for "http://localhost:9090/-/ready"
    wait_for "http://localhost:3001/api/health"
    wait_for "http://localhost:16686"
    ;;
  web)
    up
    wait_for "http://localhost:8000/ready" 120
    wait_for "http://localhost:3000"
    ;;
  *) echo "unknown profile: $PROFILE" >&2; exit 2 ;;
esac
echo "profile $PROFILE: ok"
