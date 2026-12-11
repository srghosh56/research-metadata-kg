#!/usr/bin/env bash
# Run Neo4j Community from project-local tarballs (no Docker, nothing installed
# system-wide). Usage: scripts/neo4j_local.sh start|stop|status
# Expects data/tools/<jdk-21...> and data/tools/neo4j-community-5.26.4 (see docs/DECISIONS.md D-015).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TOOLS="$ROOT/data/tools"
JDK="$(find "$TOOLS" -maxdepth 1 -type d -name 'jdk-21*' | head -1)"
export JAVA_HOME="$JDK/Contents/Home"
export NEO4J_HOME="$TOOLS/neo4j-community-5.26.4"
export PATH="$JAVA_HOME/bin:$PATH"
PASSWORD="${NEO4J_PASSWORD:-localdevpassword}"

case "${1:-status}" in
  start)
    if [ ! -f "$NEO4J_HOME/data/dbms/auth.ini" ]; then
      "$NEO4J_HOME/bin/neo4j-admin" dbms set-initial-password "$PASSWORD"
    fi
    # keep memory modest on a 16 GB laptop
    sed -i '' -e 's/^#*server.memory.heap.max_size=.*/server.memory.heap.max_size=1g/' \
      -e 's/^#*server.memory.pagecache.size=.*/server.memory.pagecache.size=512m/' "$NEO4J_HOME/conf/neo4j.conf"
    "$NEO4J_HOME/bin/neo4j" start
    for _ in $(seq 1 60); do
      if "$NEO4J_HOME/bin/neo4j" status >/dev/null 2>&1 && nc -z localhost 7687; then echo "neo4j ready"; exit 0; fi
      sleep 1
    done
    echo "neo4j did not become ready" >&2; exit 1 ;;
  stop) "$NEO4J_HOME/bin/neo4j" stop ;;
  *) "$NEO4J_HOME/bin/neo4j" status ;;
esac
