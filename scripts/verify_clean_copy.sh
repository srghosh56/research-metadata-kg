#!/usr/bin/env bash
# Verify the quick start from a clean copy: only files a fresh clone would
# contain (everything ignored by .gitignore is excluded), a fresh virtual
# environment, then lint, unit tests and the offline tiny-slice pipeline.
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:-$(mktemp -d)}/clean-copy"
rm -rf "$DEST"
mkdir -p "$DEST"

rsync -a --exclude-from="$SRC/.gitignore" --exclude=".git" "$SRC/" "$DEST/"
cd "$DEST"
echo "copied to $DEST ($(find . -type f | wc -l | tr -d ' ') files)"

uv sync --extra dev --extra ml --extra agent --extra api --extra embeddings --extra search --extra graph
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy
uv run pytest -q

export KG_DATA_DIR="$DEST/.verify-data" DATABASE_URL="sqlite:///$DEST/.verify-data/ops.sqlite"
uv run kg pipeline fixtures > /dev/null
uv run kg pipeline fixtures > /dev/null   # second run must succeed unchanged (idempotent)
uv run kg reason compare-cq > /dev/null
uv run kg eval agent --mock --modes full --limit 3 > /dev/null
echo "clean copy verified"
