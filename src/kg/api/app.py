"""REST API over the knowledge graph.

Read endpoints are public; curation decisions need an API key whose SHA-256
hash is listed in API_KEY_HASHES. /sparql is guarded (read-only forms,
parse check, LIMIT, timeout, size caps, rate limit).
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

from kg import __version__
from kg.api.catalog import build_catalog
from kg.api.security import RateLimiter, require_api_key
from kg.load.guard import GuardError, guard, run_with_timeout
from kg.load.store import GraphStore, open_query_store
from kg.ops import db
from kg.settings import load_config

ID_NS = "https://w3id.org/rmkg/id/"
MAX_QUERY_CHARS = 10_000
MAX_ROWS = 1_000

HTTP_REQUESTS = Counter("rmkg_api_requests_total", "API requests", ["route", "status"])
HTTP_LATENCY = Histogram("rmkg_api_request_seconds", "API request latency", ["route"])
SPARQL_ERRORS = Counter("rmkg_sparql_errors_total", "Rejected or failed SPARQL queries", ["reason"])
SPARQL_LATENCY = Histogram("rmkg_sparql_seconds", "SPARQL execution latency")
AGENT_REPAIRS = Counter("rmkg_agent_repairs_total", "Agent SPARQL repair attempts")
LLM_TOKENS = Counter("rmkg_llm_tokens_total", "LLM tokens used by the agent", ["kind"])


class SparqlRequest(BaseModel):
    query: str = Field(max_length=MAX_QUERY_CHARS)


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    mode: str = Field(default="full", pattern="^(none|ontology|full)$")


class Decision(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


def resolve_iri(entity_id: str) -> str:
    """Accept a full IRI or the path below https://w3id.org/rmkg/id/.
    Servers decode %2F in paths, so DOI-based ids are re-encoded here."""
    if entity_id.startswith(("http://", "https://")):
        return entity_id
    entity_id = entity_id.lstrip("/")
    if entity_id.startswith("output/doi/"):
        return ID_NS + "output/doi/" + quote(entity_id[len("output/doi/") :], safe="")
    return ID_NS + entity_id


_COLLECTOR_REGISTERED = False


def _register_pipeline_metrics() -> None:
    global _COLLECTOR_REGISTERED
    if not _COLLECTOR_REGISTERED:
        from prometheus_client import REGISTRY

        from kg.ops.metrics import PipelineCollector

        REGISTRY.register(PipelineCollector())
        _COLLECTOR_REGISTERED = True


def create_app(store: GraphStore | None = None) -> FastAPI:
    cfg = load_config()
    app = FastAPI(
        title="Research Metadata Knowledge Graph API",
        version=__version__,
        description="Entities, search, guarded SPARQL, change impact, the graph agent, quality, runs, "
        "curation and a DCAT catalogue.",
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"]
    )
    state: dict[str, Any] = {"store": store, "agent": None, "index": None, "search": None}
    sparql_limiter = RateLimiter(rate_per_minute=60, burst=20)
    ask_limiter = RateLimiter(rate_per_minute=10, burst=5)
    agent_cfg = cfg.section("agent")
    sparql_timeout = float(agent_cfg.get("sparql_timeout_seconds", 20))

    def get_store() -> GraphStore:
        if state["store"] is None:
            state["store"] = open_query_store()
        result: GraphStore = state["store"]
        return result

    def get_index() -> Any:
        if state["index"] is None:
            from kg.agent.tools import EntityIndex

            state["index"] = EntityIndex(get_store())
        return state["index"]

    @app.middleware("http")
    async def metrics_mw(request: Request, call_next: Any) -> Response:
        start = time.perf_counter()
        response: Response = await call_next(request)
        # route template (not the raw path) keeps label cardinality bounded
        path = getattr(request.scope.get("route"), "path", "unmatched")
        HTTP_REQUESTS.labels(path, str(response.status_code)).inc()
        HTTP_LATENCY.labels(path).observe(time.perf_counter() - start)
        return response

    # ---------------------------------------------------------- ops

    @app.get("/health", tags=["ops"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/ready", tags=["ops"])
    def ready() -> dict[str, Any]:
        checks: dict[str, str] = {}
        try:
            get_store().query("ASK { ?s ?p ?o }")
            checks["store"] = "ok"
        except Exception as exc:
            checks["store"] = f"error: {exc}"
        try:
            db.init_db()
            with db.session_scope() as session:
                session.query(db.RunStat).first()
            checks["database"] = "ok"
        except Exception as exc:
            checks["database"] = f"error: {exc}"
        if any(v != "ok" for v in checks.values()):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, checks)
        return {"status": "ready", "checks": checks}

    @app.get("/metrics", tags=["ops"])
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    # ---------------------------------------------------------- entities

    @app.get("/entities/{entity_id:path}", tags=["graph"])
    def get_entity(entity_id: str, limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
        iri = resolve_iri(entity_id)
        s = get_store()
        out_rows = s.query(
            f"""PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
            PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
            SELECT ?p ?o (SAMPLE(?l) AS ?label) WHERE {{
              <{iri}> ?p ?o . OPTIONAL {{ ?o rmkg:title|rmkg:name|skos:prefLabel ?l }}
            }} GROUP BY ?p ?o LIMIT {limit}"""
        )
        if not out_rows:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no statements about {iri}")
        in_rows = s.query(
            f"""PREFIX rmkg: <https://w3id.org/rmkg/ontology#>
            PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
            SELECT ?s ?p (SAMPLE(?l) AS ?label) WHERE {{
              ?s ?p <{iri}> . OPTIONAL {{ ?s rmkg:title|rmkg:name|skos:prefLabel ?l }}
              FILTER(?p != <http://www.w3.org/ns/prov#wasGeneratedBy>)
            }} GROUP BY ?s ?p LIMIT {limit}"""
        )
        prov_rows = s.query(
            f"""PREFIX prov: <http://www.w3.org/ns/prov#>
            SELECT DISTINCT ?g ?run ?started WHERE {{
              GRAPH ?g {{ <{iri}> ?p ?o }}
              OPTIONAL {{ ?g prov:wasGeneratedBy ?run . OPTIONAL {{ ?run prov:startedAtTime ?started }} }}
            }} LIMIT 50"""
        )
        label = next(
            (r["o"] for r in out_rows if r["p"].endswith(("#title", "#name", "core#prefLabel"))), None
        )
        types = [r["o"] for r in out_rows if r["p"].endswith("22-rdf-syntax-ns#type")]
        return {
            "iri": iri,
            "label": label,
            "types": types,
            "outgoing": out_rows,
            "incoming": in_rows,
            "provenance": prov_rows,
        }

    def get_search_index() -> Any:
        if state.get("search") is None:
            from kg.index.search import LocalIndex, get_embedder

            index = LocalIndex.load()
            if index.docs:
                try:
                    index.embedder = get_embedder()
                except Exception:  # embeddings unavailable: BM25 still works
                    index.embedder = None
            state["search"] = index
        return state["search"]

    @app.get("/search", tags=["graph"])
    def search(
        q: str = Query(min_length=2, max_length=200),
        limit: int = Query(10, ge=1, le=50),
        mode: str = Query("hybrid", pattern="^(label|bm25|dense|hybrid)$"),
        kind: str | None = Query(None, pattern="^(output|person|organisation|subject)$"),
        type: str | None = Query(None, pattern="^(Dataset|Software|Publication|OtherOutput)$"),
        year: int | None = Query(None, ge=1900, le=2100),
        licence: str | None = Query(None, max_length=200),
    ) -> dict[str, Any]:
        """Hybrid (BM25 + dense, RRF) search over outputs with facets; `label`
        mode finds any entity (people, organisations, subjects) by name."""
        index = get_search_index()
        if mode == "label" or not index.docs:
            hits = get_index().search(q, limit=limit * 3 if kind else limit)
            results = [h.as_dict() for h in hits if kind is None or h.kind == kind][:limit]
            return {"query": q, "mode": "label", "results": results, "facets": {}}
        filters: dict[str, str | int] = {}
        if type:
            filters["type"] = type
        if year:
            filters["year"] = year
        if licence:
            filters["licence"] = licence
        effective = mode if (mode == "bm25" or index.embedder is not None) else "bm25"
        hits = index.search(q, mode=effective, limit=limit, filters=filters or None)
        return {
            "query": q,
            "mode": effective,
            "results": [h.as_dict() for h in hits],
            "facets": index.facets(q, filters=filters or None, top=8),
        }

    @app.get("/examples", tags=["graph"])
    def examples() -> dict[str, Any]:
        """The example and competency-question SPARQL queries (playground)."""
        from kg.settings import PROJECT_ROOT

        out = []
        for path in sorted((PROJECT_ROOT / "queries").glob("*/*.rq")):
            if path.parent.name == "eval":
                continue
            text = path.read_text(encoding="utf-8")
            title = text.splitlines()[0].lstrip("# ").removeprefix("CQ: ")
            out.append({"id": path.stem, "group": path.parent.name, "title": title, "query": text})
        return {"examples": out}

    @app.get("/anomalies", tags=["quality"])
    def anomalies() -> dict[str, Any]:
        """Flagged weeks from the latest `kg anomalies run` and the detector evaluation."""
        import json as _json

        from kg.settings import data_dir

        current = data_dir("eval") / "anomalies_current.json"
        report = data_dir("eval") / "anomaly_report.json"
        return {
            "alerts": _json.loads(current.read_text()) if current.exists() else [],
            "evaluation": _json.loads(report.read_text()) if report.exists() else None,
        }

    limited = [Depends(sparql_limiter.dependency)]

    @app.get("/sparql", tags=["graph"], operation_id="sparql_get", dependencies=limited)
    async def sparql_get(
        request: Request, query: str | None = Query(None, max_length=MAX_QUERY_CHARS)
    ) -> dict[str, Any]:
        """Guarded read-only SPARQL (query string parameter)."""
        return await sparql(request, query)

    @app.post("/sparql", tags=["graph"], operation_id="sparql_post", dependencies=limited)
    async def sparql_post(
        request: Request, query: str | None = Query(None, max_length=MAX_QUERY_CHARS)
    ) -> dict[str, Any]:
        """Guarded read-only SPARQL (JSON, form or application/sparql-query body)."""
        return await sparql(request, query)

    async def sparql(request: Request, query: str | None) -> dict[str, Any]:
        text = query
        if request.method == "POST":
            content_type = request.headers.get("content-type", "")
            if "application/json" in content_type:
                text = SparqlRequest(**(await request.json())).query
            elif "application/sparql-query" in content_type:
                text = (await request.body()).decode("utf-8")
            else:
                form = await request.form()
                text = str(form.get("query", "")) or text
        if not text or len(text) > MAX_QUERY_CHARS:
            SPARQL_ERRORS.labels("size").inc()
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"query required, at most {MAX_QUERY_CHARS} chars"
            )
        try:
            guarded = guard(text, limit=MAX_ROWS)
        except GuardError as exc:
            SPARQL_ERRORS.labels("guard").inc()
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        start = time.perf_counter()
        try:
            rows = run_with_timeout(lambda: get_store().query(guarded.sparql), sparql_timeout)
        except TimeoutError as exc:
            SPARQL_ERRORS.labels("timeout").inc()
            raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, str(exc)) from exc
        except Exception as exc:
            SPARQL_ERRORS.labels("engine").inc()
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"query failed: {exc}") from exc
        SPARQL_LATENCY.observe(time.perf_counter() - start)
        return {"query": guarded.sparql, "form": guarded.form, "count": len(rows), "rows": rows[:MAX_ROWS]}

    @app.get("/impact/{entity_id:path}", tags=["graph"])
    def impact(
        entity_id: str,
        depth: int = Query(3, ge=1, le=6),
        limit: int = Query(100, ge=1, le=500),
        second_ring: bool = True,
    ) -> dict[str, Any]:
        from kg.impact.analysis import impact as run_impact

        return run_impact(
            resolve_iri(entity_id),
            max_depth=depth,
            max_results=limit,
            second_ring=second_ring,
            store=get_store(),
        )

    @app.get("/impact-changes/{entity_id:path}", tags=["graph"])
    def impact_changes(entity_id: str, since: str | None = None) -> dict[str, Any]:
        from kg.impact.analysis import changes_since

        iri = resolve_iri(entity_id)
        return {"iri": iri, "since": since, "changes": changes_since(iri, since)}

    @app.post("/ask", tags=["agent"], dependencies=[Depends(ask_limiter.dependency)])
    def ask(body: AskRequest) -> dict[str, Any]:
        from kg.agent.graph import GraphAgent

        if state["agent"] is None:
            state["agent"] = GraphAgent(store=get_store())
        result = state["agent"].ask(body.question, mode=body.mode)
        if result.repaired:
            AGENT_REPAIRS.inc(max(0, result.attempts - 1))
        LLM_TOKENS.labels("prompt").inc(result.prompt_tokens)
        LLM_TOKENS.labels("completion").inc(result.completion_tokens)
        payload: dict[str, Any] = result.as_dict()
        payload["rows"] = payload["rows"][:50]
        return payload

    # ---------------------------------------------------------- ops store

    @app.get("/quality", tags=["quality"])
    def quality() -> dict[str, Any]:
        from sqlalchemy import func

        db.init_db()
        with db.session_scope() as session:
            latest = session.query(db.QualityScore.run_id).order_by(db.QualityScore.created_at.desc()).first()
            per_source: list[dict[str, Any]] = []
            history: list[dict[str, Any]] = []
            if latest:
                for source, avg, n in (
                    session.query(db.QualityScore.source, func.avg(db.QualityScore.score), func.count())
                    .filter(db.QualityScore.run_id == latest[0])
                    .group_by(db.QualityScore.source)
                    .all()
                ):
                    per_source.append({"source": source, "avg_score": round(float(avg), 4), "records": n})
            for run_id, source, avg in (
                session.query(db.QualityScore.run_id, db.QualityScore.source, func.avg(db.QualityScore.score))
                .group_by(db.QualityScore.run_id, db.QualityScore.source)
                .order_by(db.QualityScore.run_id)
                .all()
            ):
                history.append({"run_id": run_id, "source": source, "avg_score": round(float(avg), 4)})
            issues = (
                session.query(db.ValidationIssue.severity, db.ValidationIssue.message, func.count())
                .group_by(db.ValidationIssue.severity, db.ValidationIssue.message)
                .order_by(func.count().desc())
                .limit(20)
                .all()
            )
        return {
            "latest_run": latest[0] if latest else None,
            "per_source": per_source,
            "history": history,
            "top_issues": [{"severity": s, "message": m, "count": c} for s, m, c in issues],
        }

    @app.get("/runs", tags=["quality"])
    def runs(limit: int = Query(50, ge=1, le=500), stage: str | None = None) -> dict[str, Any]:
        db.init_db()
        with db.session_scope() as session:
            query = session.query(db.RunStat).order_by(db.RunStat.started_at.desc())
            if stage:
                query = query.filter(db.RunStat.stage == stage)
            rows = query.limit(limit).all()
            return {
                "runs": [
                    {
                        "run_id": r.run_id,
                        "source": r.source,
                        "stage": r.stage,
                        "started_at": r.started_at.isoformat() if r.started_at else None,
                        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                        "counts": r.counts,
                    }
                    for r in rows
                ]
            }

    @app.get("/curation", tags=["curation"])
    def curation_list(
        status_filter: str = Query("pending", alias="status", pattern="^(pending|accepted|rejected)$"),
        limit: int = Query(100, ge=1, le=500),
    ) -> dict[str, Any]:
        from kg.ops.curation import list_suggestions

        return {"status": status_filter, "suggestions": list_suggestions(status_filter, limit)}

    @app.post("/curation/{suggestion_id}/accept", tags=["curation"])
    def curation_accept(
        suggestion_id: int, body: Decision, reviewer: str = Depends(require_api_key)
    ) -> dict[str, Any]:
        from kg.ops.curation import decide

        try:
            return decide(suggestion_id, True, f"key-{reviewer}", body.reason)
        except KeyError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    @app.post("/curation/{suggestion_id}/reject", tags=["curation"])
    def curation_reject(
        suggestion_id: int, body: Decision, reviewer: str = Depends(require_api_key)
    ) -> dict[str, Any]:
        from kg.ops.curation import decide

        try:
            return decide(suggestion_id, False, f"key-{reviewer}", body.reason)
        except KeyError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    # ---------------------------------------------------------- catalogue

    @app.get("/catalog", tags=["catalogue"])
    def catalog(
        request: Request,
        format: str | None = Query(None, pattern="^(jsonld|turtle)$"),
        limit: int = Query(500, ge=1, le=5000),
        offset: int = Query(0, ge=0),
    ) -> Response:
        g = build_catalog(get_store(), limit=limit, offset=offset)
        accept = request.headers.get("accept", "")
        if format == "turtle" or (format is None and "text/turtle" in accept):
            return Response(g.serialize(format="turtle"), media_type="text/turtle")
        context = {
            "dcat": "http://www.w3.org/ns/dcat#",
            "dct": "http://purl.org/dc/terms/",
            "foaf": "http://xmlns.com/foaf/0.1/",
        }
        return Response(
            g.serialize(format="json-ld", context=context, indent=1), media_type="application/ld+json"
        )

    return app
