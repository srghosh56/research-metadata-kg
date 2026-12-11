# Architecture

```mermaid
flowchart LR
  subgraph Sources
    Z[Zenodo OAI-PMH<br/>oai_dc · oai_datacite]
    D[DataCite REST]
    L[Landing pages<br/>schema.org JSON-LD]
    G[GitHub<br/>CodeMeta · CFF]
    A[Identifiers and vocabulary<br/>ORCID · ROR · UNESCO]
  end
  subgraph Pipeline["Pipeline (kg CLI, idempotent; Airflow DAGs)"]
    H[harvest<br/>marks · hashes · rate limits] --> M[map<br/>YAML crosswalks]
    M --> K[link<br/>blocking · rule + ML matchers]
    K --> V[validate<br/>SHACL · quarantine · quality]
    V --> LO[load<br/>named graph per record · PROV-O · diffs]
    LO --> R[reason<br/>OWL 2 RL → inferred graph]
  end
  Z & D & L & G --> H
  A --> K
  R --> OX[(Oxigraph<br/>system of record)]
  OX --> QL[(QLever<br/>read replica)]
  OX --> IX[(Search index<br/>BM25 + dense, RRF)]
  OX --> NE[(Neo4j projection)]
  PG[(PostgreSQL / SQLite<br/>state · runs · quality · curation)]
  H & V & LO & K -.-> PG
  subgraph Serving
    API[FastAPI<br/>entities · search · guarded SPARQL · impact · ask · curation · DCAT]
    MCP[MCP server]
    AG[LangGraph agent<br/>NL → SPARQL · repair · propose_curation]
    WEB[Next.js web app]
    GR[GraphRAG]
  end
  OX & IX & PG --> API
  AG --> API
  API --> WEB
  OX --> MCP
  IX & OX --> GR
  API -. metrics .-> PR[Prometheus → Grafana]
  API -. traces .-> JA[Jaeger]
```

## Layers

| Layer | Responsibility | Where |
|---|---|---|
| Harvest | Incremental, polite fetching; raw cache; record state; run statistics | `src/kg/harvest` |
| Map | Source formats → ontology through declarative crosswalks | `mappings/`, `src/kg/map` |
| Link | Person/organisation resolution; linkset; curation suggestions | `src/kg/link` |
| Validate | SHACL, quarantine, quality scores, curation store | `shapes/`, `src/kg/validate`, `src/kg/ops/curation.py` |
| Load & reason | Named graphs, provenance, diffs, dumps, OWL 2 RL | `src/kg/load`, `src/kg/reason` |
| Use | Impact, agent, API, MCP, search, projection, enrichment, GraphRAG | `src/kg/{impact,agent,api,mcp,index,project,enrich,graphrag}` |
| Operate | Orchestration, metrics, traces, anomaly detection, deployment | `dags/`, `src/kg/ops`, `deploy/` |

## Key contracts

- **One named graph per source record**: replace = drop + insert; deletion = drop; provenance attaches to
  the graph (`prov:wasGeneratedBy` the run, `prov:wasDerivedFrom` the mapped file).
- **Identifier-first IRIs**: outputs by DOI, people by ORCID, organisations by ROR, so the same entity from
  different sources merges by construction; everything else goes through entity resolution.
- **Humans approve writes**: entity resolution, enrichment and the agent only create suggestions; accepted
  ones land in the `curation` named graph with the reviewer recorded.
- **Every command is idempotent**, so retries, backfills and re-runs converge to the same state.
