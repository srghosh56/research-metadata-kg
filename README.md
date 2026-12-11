# Research Metadata Knowledge Graph

A knowledge graph of open research outputs — datasets, software and publications — and the people,
organisations and subjects behind them, built like a product: incremental harvesting, declarative
mappings into one OWL ontology, entity resolution, SHACL quality gates, provenance for every triple,
change-impact analysis, and a natural-language agent that answers in SPARQL and can only *propose*
changes for human approval.

Public sources describe the same things differently: Zenodo's OAI-PMH feed (Dublin Core and DataCite
XML), the DataCite REST API, schema.org JSON-LD on landing pages, and CodeMeta / CITATION.cff files in
linked GitHub repositories. This project harvests them politely and incrementally, maps them through
YAML crosswalks, resolves people and organisations using ORCID and ROR identifiers, validates with SHACL, and
loads one named graph per source record with PROV-O lineage into Oxigraph.

The same patterns carry over to enterprise and industrial ontologies (products, parts, suppliers,
engineering changes): see [docs/ENTERPRISE_MAPPING.md](docs/ENTERPRISE_MAPPING.md).

## What it does today

| Area | What exists |
|---|---|
| Harvesting | Async harvesters behind one `fetch_since(mark)` interface: OAI-PMH (resumption tokens, `from`, deleted records, OAI errors), DataCite (cursor paging, `updated`, batched DOI queries), landing-page JSON-LD, GitHub CodeMeta/CFF. Token-bucket rate limits, backoff with jitter, Retry-After, conditional requests, content-addressed raw cache, per-record hashes so unchanged records are skipped, per-run statistics. |
| Ontology | `ontology/rmkg.ttl` (OWL 2) reusing schema.org, DCAT 3, PROV-O, SKOS and DCMI; inverse, transitive, functional and disjointness axioms and a property chain; 20 competency questions with tests; a JSON-LD context. See [docs/ONTOLOGY.md](docs/ONTOLOGY.md). |
| Mapping | Six YAML crosswalks (oai_dc, DataCite XML, DataCite JSON, schema.org JSON-LD, CodeMeta, CFF) interpreted by one generic mapper with transforms (dates, SPDX licences, language tags, name splitting, identifier normalisation). [docs/MAPPING.md](docs/MAPPING.md) is generated from the YAML. UNESCO Thesaurus loaded as its own graph; keywords linked by exact label match. |
| Entity resolution | Exact ORCID; blocking + features (rapidfuzz names, affiliation / co-author / subject overlap, year distance, shared output); a weighted rule matcher and scikit-learn classifiers; certain links applied, uncertain ones queued for review. Evaluated by masking ORCIDs with a person-level train/test split. |
| Validation & curation | SHACL shapes per class; violations quarantined with reasons; quality score per record and source over runs; a curation queue whose accepted suggestions land in a `curation` named graph with PROV-O. See [docs/QUALITY.md](docs/QUALITY.md). |
| Load & reasoning | One named graph per source record (replace = drop + insert), PROV-O run activities, per-run diffs, N-Quads dumps, OWL 2 RL materialisation into an `inferred` graph; 25 example queries in `queries/examples/`. |
| Impact | `kg impact show <IRI>` / `GET /impact/{id}`: affected entities ranked by path length and link type, each with the path that explains it; "what changed since run N". |
| Agent | LangGraph agent: scope check, entity lookup, ontology context, few-shot examples, SPARQL generation, guard (read-only, known terms, LIMIT), timeout, repair loop, answers citing IRIs; impact tool; `propose_curation` creates pending suggestions only. LLM responses cached on disk; deterministic mock for tests. |
| API & MCP | FastAPI: entities, search, guarded SPARQL, impact, ask, quality, runs, curation (hashed API keys), DCAT catalogue (JSON-LD/Turtle), examples, anomalies, health/ready/metrics. MCP server with six tools, none of which can change the graph. |
| Search | Documents built from the graph by SPARQL; BM25 with facets plus CPU sentence-transformers embeddings, fused by reciprocal rank fusion; full and diff-driven incremental builds; OpenSearch backend for the `search` profile. |
| Property graph | Neo4j projection (Output, Person, Organization, Subject; seven relationship types) loaded with the official driver; 12 Cypher queries with SPARQL twins; collaboration-network analytics with networkx. See [docs/RDF_VS_PROPERTY_GRAPH.md](docs/RDF_VS_PROPERTY_GRAPH.md). |
| Enrichment | Subject suggestions for records without subjects: TF-IDF + logistic regression, an LLM choosing from retrieved SKOS candidates (validated structured output with evidence spans), and classifier-then-LLM verification; all become curation suggestions. |
| GraphRAG | Vector RAG, GraphRAG (entity linking + bounded k-hop subgraph) and a hybrid, evaluated on SPARQL-gold questions and an LLM judge prepared for human calibration. |
| Read replica (experimental) | Qleverfile and compose service for a QLever replica built from the N-Quads dump, with an equality-and-latency comparison command; 16 of 25 queries agree so far. See [docs/STORES.md](docs/STORES.md). |
| Anomalies | Per-source weekly series (volume, change rate, per-field coverage, violations, quality); robust z-score and IsolationForest; evaluation with injected incidents. |
| Web app | Next.js + TypeScript: search with facets, entity pages with a Cytoscape.js neighbourhood and provenance, impact view with highlighted paths, quality/anomaly dashboard, curation queue, SPARQL playground, "Ask the graph"; typed client generated from OpenAPI; Playwright smoke test. |
| Operations | Airflow 3 DAGs per source ([docs/ORCHESTRATION.md](docs/ORCHESTRATION.md)); Prometheus metrics, OpenTelemetry traces to Jaeger, Grafana dashboard, unit-tested alert rules, [runbook](docs/RUNBOOK.md); non-root Docker images; Helm chart with an install test on kind (CI job); CI workflow. |

### Key results

Measured on the default slice (31,235 harvested records). Every figure is produced by a command, and the
commands, full tables and analysis of weak spots are in [RESULTS.md](RESULTS.md).

| Area | Result |
|---|---|
| Validation | 31,233 records checked; 1 quarantined by SHACL |
| Entity resolution | Blocking removes 99.88 % of candidate comparisons; recall ceiling 0.91 |
| Search (50 queries) | NDCG@10: BM25 0.746, hybrid 0.633, dense 0.498. Hybrid search does not beat BM25 on this slice yet |
| Agent (60 questions, local 7B model) | Execution accuracy 8.3 % with no context, 26.7 % with ontology + examples + entities |
| GraphRAG (50 questions) | Answer recall 0.28 with vector RAG, 0.66 with graph retrieval; judged faithful 0.64 vs 0.86. Retrieval was tuned on these questions, so expect less on new ones |
| Subject enrichment | Classifier P@1 0.86; LLM choice 0.50 |
| Reasoning | OWL 2 RL inference changes 1 of 20 competency questions (123 → 670 rows) |

## Quick start

Requirements: [uv](https://docs.astral.sh/uv/) (Python 3.12 is provisioned by uv). Docker is optional.

```bash
make setup                 # uv sync --all-extras into ./.venv
cp .env.example .env       # contact email, LLM endpoint, optional tokens

# Offline tiny slice from the recorded fixtures (no network, ~15 s)
uv run kg pipeline fixtures

# Or harvest the default slice (~31,000 records; rate limits make this take tens of minutes)
uv run kg harvest run --slice default
uv run kg pipeline run --skip-harvest      # map, link, validate, load, vocab, reason
```

Explore:

```bash
uv run kg impact show "https://w3id.org/rmkg/id/subject/rse"
uv run kg agent ask "How many datasets are there?"   # needs an LLM endpoint in .env, e.g. Ollama
make api                   # http://localhost:8000/docs
uv run kg mcp serve        # MCP over stdio
```

Without Docker, the pipeline uses an embedded Oxigraph store and SQLite. With Docker:

```bash
make up PROFILE=core       # Oxigraph server :7878 + PostgreSQL :5433
export DATABASE_URL=postgresql+psycopg2://kg:kg@localhost:5433/kg
uv run alembic upgrade head
uv run kg pipeline fixtures          # always builds the embedded store

# publish it to the server, then point the API and MCP server there
curl -f -X PUT -H "Content-Type: application/n-quads" -T "$(uv run kg load dump)" http://localhost:7878/store
export OXIGRAPH_URL=http://localhost:7878
```

The pipeline writes the embedded store, which allows one writing process. Serve the API after the pipeline
finishes, or serve a published dump from the Oxigraph server so that reads continue while the pipeline runs.

### Connecting an MCP client

Any MCP client that launches stdio servers can use the graph tools. Example client configuration:

```json
{
  "mcpServers": {
    "research-metadata-kg": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/research-metadata-kg", "kg", "mcp", "serve"]
    }
  }
}
```

Tools: `search_entities`, `get_entity`, `run_sparql` (read-only), `impact`, `ask_graph`,
`list_curation_suggestions`.

### Write endpoints

Curation decisions need an API key. Configure only its SHA-256 hash:

```bash
python -c "import hashlib; print(hashlib.sha256(b'your-key').hexdigest())"   # -> API_KEY_HASHES in .env
curl -X POST localhost:8000/curation/1/accept -H 'X-API-Key: your-key' -H 'content-type: application/json' -d '{}'
```

### Profiles

| Profile | Command | What starts |
|---|---|---|
| core | `make up PROFILE=core` | Oxigraph server (:7878), PostgreSQL (:5433) |
| search | `make up PROFILE=search` | OpenSearch single node (:9200, security plugin disabled — local only); `uv run kg index opensearch` |
| neo4j | `make up PROFILE=neo4j` | Neo4j Community (:7474/:7687); `uv run kg project run` |
| qlever | `make up PROFILE=qlever` | QLever on an index built from `kg load dump` (deploy/qlever/Qleverfile) |
| airflow | `make up PROFILE=airflow` | Airflow standalone (:8080) with the project's DAGs, plus the `core` services |
| monitoring | `make up PROFILE=monitoring` | Prometheus (:9090), Grafana (:3001), Jaeger (:16686) |
| web | `make up PROFILE=web` | API (:8000) and web app (:3000) images, plus the `core` services |

Never start all profiles at once on a 16 GB laptop; `core` plus one other is the intended use. Without
Docker: Neo4j can run from project-local tarballs (`scripts/neo4j_local.sh`), the web app with `make api`
and `make web`.

## Development

```bash
make test        # unit tests: recorded fixtures only, no network
make lint        # ruff + mypy --strict
make web-check   # web lint, type-check, build
make e2e         # Playwright smoke test on the offline fixture slice
make docs        # documentation site (mkdocs)
uv run pytest -m docker tests/integration   # testcontainers: Oxigraph server, PostgreSQL
```

## Layout

```
src/kg/        harvest, map, link, validate, load, reason, impact, agent, api, mcp,
               index, project, enrich, graphrag, ops
ontology/      OWL ontology and JSON-LD context
mappings/      YAML crosswalks per source format
shapes/        SHACL shapes
queries/       competency questions, example queries, agent benchmark
tests/         unit tests (offline fixtures) and integration tests (testcontainers)
docs/          design documentation
```

## Data and licences

Harvested metadata is CC0 (Zenodo, DataCite, ROR, ORCID public data, Wikidata); the UNESCO Thesaurus is
CC BY-SA 3.0 IGO. Raw harvested data is not part of the repository; see
[docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).

## Results, limitations and next steps

Every number, with the command that produces it, is in [RESULTS.md](RESULTS.md), including what did not
work well and the planned next steps.

## Licence

MIT — see [LICENSE](LICENSE).
