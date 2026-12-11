.DEFAULT_GOAL := help
PROFILE ?= core
SLICE ?= default

help: ## Show available targets
	@grep -E '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "%-14s %s\n", $$1, $$2}'

setup: ## Create the virtualenv and install all dependency groups
	uv sync --all-extras
	uv run pre-commit install || true

up: ## Start a compose profile: make up PROFILE=core
	docker compose --profile $(PROFILE) up -d

down: ## Stop all compose services
	docker compose --profile '*' down

harvest: ## Harvest all configured sources incrementally
	uv run kg harvest run --slice $(SLICE)

map: ## Map raw records into ontology triples
	uv run kg map run

link: ## Run entity resolution
	uv run kg link run

validate: ## SHACL-validate mapped records, quarantine failures
	uv run kg validate run

load: ## Load named graphs with provenance into the SPARQL store
	uv run kg load run

reason: ## Materialise OWL 2 RL inferences into the inferred graph
	uv run kg reason run

impact: ## Change-impact for an IRI: make impact IRI=https://...
	uv run kg impact show "$(IRI)"

index: ## Build / update the hybrid search index
	uv run kg index run

project: ## Project the RDF graph into Neo4j
	uv run kg project run

enrich: ## Subject classification + LLM enrichment suggestions
	uv run kg enrich run

pipeline: ## harvest -> map -> link -> validate -> load -> reason
	uv run kg pipeline run --slice $(SLICE)

api: ## Run the FastAPI server locally
	uv run uvicorn kg.api.app:create_app --factory --reload --port 8000

mcp: ## Run the MCP server (stdio)
	uv run kg mcp serve

web: ## Run the Next.js dev server (API at NEXT_PUBLIC_API_URL, default :8000)
	cd web && npm run dev

web-check: ## Web lint, type-check and production build
	cd web && npm run lint && npm run typecheck && npm run build

e2e: ## Playwright smoke test on the offline fixture slice (API + web started for you)
	./scripts/e2e.sh

openapi: ## Export the OpenAPI schema and regenerate the typed web client
	uv run python scripts/export_openapi.py && cd web && npm run gen:api

eval: ## Run all evaluations that need no manual labels
	uv run kg eval all

eval-labels: ## Score the label files you filled in under docs/labels/
	uv run kg eval labels

anomalies: ## Detect anomalies in run statistics and quality history
	uv run kg anomalies run

test: ## Unit tests (offline); add DOCKER=1 for integration tests
	uv run pytest $(if $(DOCKER),-m "docker or not docker",)

lint: ## Ruff + mypy
	uv run ruff check src tests
	uv run ruff format --check src tests
	uv run mypy

monitoring-check: ## Validate and unit-test Prometheus alert rules (needs promtool)
	cd deploy/prometheus && promtool check rules alerts.yml && promtool test rules alerts_test.yml

docs: ## Build the mkdocs site
	uv run mkdocs build

helm-test: ## Lint and install the Helm chart on a local kind cluster
	./scripts/helm_test.sh

.PHONY: help setup up down harvest map link validate load reason impact index \
        project enrich pipeline api mcp web web-check e2e openapi eval eval-labels anomalies test lint \
        monitoring-check docs helm-test
