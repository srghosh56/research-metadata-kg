#!/usr/bin/env bash
# End-to-end smoke test: offline fixture slice → API → web app → Playwright.
# Everything lives in a temporary data directory; nothing touches data/.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="${E2E_WORK:-$(mktemp -d)}"
API_PORT="${E2E_API_PORT:-8100}"
WEB_PORT="${E2E_WEB_PORT:-3100}"
KEY="e2e-key"

export KG_DATA_DIR="$WORK/data" DATABASE_URL="sqlite:///$WORK/data/ops.sqlite" KG_EMBEDDINGS_MOCK=1
export API_KEY_HASHES="$(python3 -c "import hashlib; print(hashlib.sha256(b'$KEY').hexdigest())")"
export PLAYWRIGHT_BROWSERS_PATH="$ROOT/web/.playwright-browsers"

cd "$ROOT"
uv run kg pipeline fixtures > /dev/null
uv run kg index run --full > /dev/null
uv run python - <<'PY'
from kg.ops import db
db.init_db()
with db.session_scope() as s:
    s.add(db.CurationSuggestion(kind="licence", origin="agent",
          subject_iri="https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.14290430",
          payload={"license_iri": "https://spdx.org/licenses/CC-BY-4.0"}, confidence=0.9))
PY

uv run uvicorn kg.api.app:create_app --factory --port "$API_PORT" > "$WORK/api.log" 2>&1 &
API_PID=$!
trap 'kill $API_PID ${WEB_PID:-} 2>/dev/null || true' EXIT

cd "$ROOT/web"
NEXT_PUBLIC_API_URL="http://localhost:$API_PORT" NEXT_TELEMETRY_DISABLED=1 npx next build > "$WORK/web-build.log" 2>&1
# standalone output: static assets are copied next to the server bundle
cp -R .next/static .next/standalone/.next/static
PORT="$WEB_PORT" node .next/standalone/server.js > "$WORK/web.log" 2>&1 &
WEB_PID=$!
for _ in $(seq 1 60); do
  curl -sf "http://localhost:$API_PORT/health" > /dev/null && curl -sf "http://localhost:$WEB_PORT" > /dev/null && break
  sleep 1
done
npx playwright install chromium > /dev/null
E2E_WEB_URL="http://localhost:$WEB_PORT" E2E_API_KEY="$KEY" npx playwright test
