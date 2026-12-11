# Design decisions

Each entry: context, options, choice, consequences.

## D-001 — Run without Docker on the development laptop

- **Context.** The services (Oxigraph, PostgreSQL, OpenSearch, Neo4j, QLever, Airflow, monitoring) are
  defined as Docker Compose profiles, but requiring Docker to try the project is a high bar, and the
  development machine had none when this was decided.
- **Options.** (a) Stop and require Docker; (b) make every service optional with an embedded/local
  fallback and keep the compose files as the documented deployment path; (c) drop the services entirely.
- **Choice.** (b). The SPARQL store defaults to embedded pyoxigraph (same engine as the Oxigraph server
  image) under `data/oxigraph/`; the operational store defaults to SQLite via SQLAlchemy, with the same
  models and Alembic migrations targeting PostgreSQL. Tests needing real services are marked `docker` and
  run only where Docker exists (CI).
- **Consequences.** Everything in the pipeline runs on a bare laptop; CI exercises Oxigraph,
  PostgreSQL, the images and the Helm chart in containers. Behaviour differences between SQLite and PostgreSQL are limited by using
  only portable SQLAlchemy constructs.

## D-002 — uv-managed Python 3.12 interpreter

- **Context.** The machine's default interpreter is Python 3.9; the project pins 3.12.
- **Options.** (a) Ask for a system Python upgrade; (b) let uv provision CPython 3.12 for the project venv.
- **Choice.** (b): uv had already provisioned CPython 3.12.10 (user-local, no system change).
- **Consequences.** `uv sync` reproduces the environment anywhere uv is installed.

## D-003 — Zenodo rate limit: 0.4 requests/second

- **Context.** The first configuration used 1 req/s for Zenodo. Verified response headers show
  `x-ratelimit-limit: 30` per minute with `retry-after` on every response.
- **Options.** (a) Keep 1 req/s and rely on 429 retries; (b) stay under the published limit.
- **Choice.** (b): 0.4 req/s for OAI-PMH *and* landing pages (same host), plus Retry-After honouring.
- **Consequences.** A default-slice harvest takes tens of minutes, but never triggers throttling.

## D-004 — Zenodo community sets chosen by verification

- **Context.** Draft sets (`user-zenodo`, `user-dlr-de`, …) return `noRecordsMatch`. Sets were probed
  with `ListRecords` on 2026-11-22.
- **Choice.** Research-software and open-data communities that exist: `user-rse` (156 records),
  `user-pyopensci` (72), `user-nfdi4ing` (243), `user-astropy`, `user-ropensci`, `user-openaire` (551),
  `user-covid-19` (3,819), and `user-eu` (185,882; capped at 6,000). Per-set caps live in config.yaml.
- **Consequences.** The default slice stays within ~10–20k records; capped sets are a bounded sample
  (the high-water mark still advances, so a capped set is a slice, not a full mirror).

## D-005 — DataCite harvested for the OAI DOIs, in batched queries, with `affiliation=true`

- **Context.** Scoping DataCite to `client-id=cern.zenodo` would mean millions of records; only
  the DOIs already found through OAI-PMH are wanted. Default DataCite JSON returns affiliations as bare strings.
- **Choice.** Batched `doi:("…" OR "…")` queries (50 DOIs) with cursor paging; DOIs new to the
  pipeline are fetched without the `updated` filter, known DOIs with it (otherwise a newly harvested
  DOI last updated before the mark would never be fetched). `affiliation=true` (verified) returns
  objects with `affiliationIdentifier` (ROR).
- **Consequences.** DataCite volume tracks the OAI slice exactly; ROR IDs become available.

## D-006 — GitHub token not sent to raw.githubusercontent.com

- **Context.** With the configured token, public raw files returned 404; without it, 200 (verified).
- **Choice.** Fetch public `codemeta.json`/`CITATION.cff` unauthenticated. No GitHub
  token is used anywhere.
- **Consequences.** Nothing to configure. Raw-host limits are generous at 0.5 req/s.

## D-007 — Real-data mapping fixes

- Zenodo `oai_datacite` puts the creator's ORCID into `<affiliation>` (and DataCite JSON mirrors it).
  The mapper rejects identifier-shaped affiliation names instead of minting fake organisations.
- Zenodo `oai_dc` uses `info:eu-repo/semantics/*` types and exports datasets/software as `other`;
  oai_dc records type as OtherOutput/Publication and the DataCite record for the same DOI refines it.
- Descriptions arrive as double-escaped HTML: a `html` transform unescapes twice and strips tags.
- Licences often arrive as names ("Creative Commons Attribution 4.0 International"); a name table maps
  them to SPDX. Access-right values (`info:eu-repo/semantics/openAccess`) are not licences and are dropped.
- Partial dates (`2024-01`) are not `xsd:date`; they become `publicationYear` instead of invalid
  `dateIssued` values (this caused 3/50 SHACL violations on the recorded RSE sample before the fix).
- `IsPartOf` links to Zenodo community URLs are skipped (communities are not research outputs).

## D-008 — Mint `rmkg:isVersionOf`

- **Context.** Zenodo relates each version to a concept DOI with DataCite `IsVersionOf`; no existing
  ontology property captured "version → version-independent concept".
- **Choice.** Mint `rmkg:isVersionOf` (not transitive, not a subproperty of `newVersionOf`).
- **Consequences.** Versions sharing a concept record are siblings in impact analysis.

## D-009 — OWL 2 RL input restricted to IRI-valued data triples

- **Context.** owlrl is pure Python. `rmkg:title owl:equivalentProperty schema:name` (and similar)
  makes RL copy every literal-valued triple, roughly doubling the store for no competency question.
- **Options.** (a) Materialise everything; (b) drop the equivalences; (c) reason over the ontology plus
  IRI-valued data triples only.
- **Choice.** (c). Transitivity, inverses, sub-properties and the property chain act on IRI-valued
  triples, so every inference the CQs rely on is kept; literal equivalences remain query-time.
  The UNESCO thesaurus graph is also excluded (SKOS hierarchy, no OWL axioms we use).
- **Consequences.** Reasoning stays laptop-sized. A consumer wanting `schema:name` copies can query
  through the equivalence or run a reasoner downstream.

## D-010 — LLM endpoint: tolerant .env parsing and model fallback

- **Context.** `.env` values carry inline notes after the value (`model   (or other-model)`), and the
  configured local model tag (`mistral:7b-instruct`) is not installed on the local Ollama server;
  `mistral:latest` (the same Mistral 7B Instruct) is. Pulling a model writes outside the project.
- **Choice.** Settings keep only the first whitespace-separated token of URL/model values; the client
  lists the server's models and uses `llm.model_fallbacks` (config.yaml) when the configured model is
  not served. Every response is cached by (model, messages, parameters), so the resolved model name is
  part of the cache key and of every reported result.
- **Consequences.** No system changes; results state the model that produced them.

## D-011 — One mapped file per record

- **Context.** Mapped files were named by raw-content hash, so a changed record left its old mapped file
  behind and the loader could reload stale triples into the record's graph; deleted records would also
  be reloaded.
- **Choice.** Mapped files are named by a hash of (source, record id) and carry the raw hash in their
  header; re-mapping happens only when the raw hash changes; deleted records lose their mapped file and
  are skipped by the loader; validation rebuilds the quarantine from scratch each run.
- **Consequences.** Map → validate → load converge to the same state on every re-run.

## D-012 — Read-side services and the embedded store

- **Context.** The embedded Oxigraph store allows one writer process; read-only opening while another
  process writes is undefined behaviour (pyoxigraph docs).
- **Choice.** The pipeline writes the embedded store; the API and MCP server open it read-only, or talk to
  an Oxigraph server through `RemoteStore` (SPARQL Protocol + Graph Store Protocol) when `OXIGRAPH_URL`
  is set (compose `core` profile). The pipeline does not write to the server: it is filled from a dump
  (README, "With Docker").
- **Consequences.** On a laptop: run the pipeline, then serve. To keep serving while the pipeline
  writes, serve a dump from the server profile.

## D-013 — Rate for GitHub raw files: 2 requests/second

- **Context.** The slice links 1,041 GitHub repositories; two files each at 0.5 req/s is ~70 minutes.
- **Choice.** 2 req/s for `raw.githubusercontent.com` (static file host with generous limits), still
  with retries, Retry-After handling and conditional requests. `kg harvest run --source code` fetches only
  these files.
- **Consequences.** About a quarter of the time; Zenodo-hosted sources keep 0.4 req/s.

## D-014 — Search: OpenSearch backend plus an in-process backend

- **Context.** OpenSearch needs Docker (`search` profile), but search and its evaluation must also run
  without it (D-001).
- **Options.** (a) Skip search until Docker exists; (b) only an in-process engine; (c) one interface, two
  backends sharing the same documents, embedder and fusion code.
- **Choice.** (c). `OpenSearchIndex` (BM25 multi-match with field boosts, keyword facets, `knn_vector`)
  for the compose profile; `LocalIndex` (Okapi BM25 k1=1.2, b=0.75; numpy cosine over normalised
  embeddings; facets) persisted under `data/index/`. Both fuse with the same client-side reciprocal rank
  fusion (k=60). Embeddings: `sentence-transformers/all-MiniLM-L6-v2` on CPU, cache under `data/hf_cache`.
- **Consequences.** Reported search metrics come from `LocalIndex`; BM25 scoring differs in detail from
  OpenSearch's (field boosts, analyzers), so absolute numbers would shift on OpenSearch while the
  comparison method stays the same.

## D-015 — Neo4j from project-local tarballs

- **Context.** The projection needs Neo4j, which must also run without Docker (D-001) or a system Java.
- **Options.** (a) Skip the projection's live comparison; (b) install Java and Neo4j system-wide; (c) unpack
  an Eclipse Temurin JDK 21 and the Neo4j Community 5.26.4 tarball under the git-ignored `data/tools/`.
- **Choice.** (c): `scripts/neo4j_local.sh start|stop|status` sets JAVA_HOME/NEO4J_HOME to those folders.
  The compose `neo4j` profile and a testcontainers test cover the Docker path.
- **Consequences.** Nothing outside the project changes; deleting `data/tools/` removes it entirely.

## D-016 — Do not materialise owl:sameAs

- **Context.** After entity resolution wrote ~33k cluster-level `owl:sameAs` links, OWL 2 RL
  materialisation slowed from ~8 to 16+ minutes with memory pressure: the RL equality rules copy every
  triple of each cluster member to all other members, which is quadratic in cluster size (one person
  appears in 166 versions of one dataset).
- **Options.** (a) Materialise anyway; (b) "smush" — rewrite members to the canonical IRI at load time;
  (c) keep identity in the linkset graph and resolve canonical IRIs at query time; exclude the linkset from
  RL reasoning.
- **Choice.** (c) now; (b) is the scale path. Analytics, search and GraphRAG resolve members to the
  canonical IRI from the linkset (e.g. `kg.project.analytics`).
- **Consequences.** Reasoning cost no longer depends on cluster sizes. Queries that must treat duplicates
  as one entity join through the linkset (or use a canonical-IRI view).

## D-017 — Order-tolerant, multi-key blocking

- **Context.** The first blocking key (normalised family name + first initial) was evaluated on the default
  slice on 2026-11-23 with `kg link eval`: blocking recall ceiling 0.728 (share of true same-person pairs
  that blocking still exposes to the matchers). The main loss was swapped name order across sources.
- **Choice.** Each person mention gets several keys (family|given-initial, last|first-initial,
  first|last-initial); pairs sharing several blocks are compared once.
- **Consequences.** Re-evaluated the same day: the ceiling rose to 0.91 with comparisons still reduced by
  more than 99.8% (RESULTS.md). Remaining misses are mostly transliteration and initial-only variants.

## D-018 — Agent evaluation: set-based execution accuracy and a data-model instruction

- **Context.** First full agent evaluation (2026-11-23, `kg eval agent`, local `mistral:latest`): execution
  accuracy 8.3% / 10.0% / 15.0% (no context / ontology / ontology + examples + entities), validity
  35.0% / 43.3% / 63.3%, tool selection 100%, refusal 90%. Error review showed (a) correct non-aggregate
  answers marked wrong because the union default graph repeats a fact once per source graph, and (b) counts
  inflated by the same duplication because the model was never told about it.
- **Choice.** Execution accuracy compares *sets* of rows (duplicates ignored; a different COUNT is still
  wrong). The SPARQL system prompt states the data-model fact for every context mode: "the default graph is
  the union of one named graph per record … use SELECT DISTINCT and COUNT(DISTINCT …)". This is a property of
  the store, not of any benchmark question.
- **Consequences.** Numbers in RESULTS.md come from the re-run; the figures above are kept here as history.

## D-019 — Documentation site: MkDocs + Material

- **Context.** The documentation site uses MkDocs with Material. Material 9.8.1 announces end of life on
  2027-05-05 (critical fixes until then) and names Zensical as its successor with mkdocs.yml compatibility.
- **Choice.** Material 9.8.1 on MkDocs 1.6.1 now (`uv run mkdocs build --strict` passes); migrate before
  the end-of-life date.
- **Consequences.** The cookbook and mapping pages
  are generated from the repository (`scripts/make_cookbook.py`, `kg map docs`).

## D-020 — Multi-hop aggregations as anchored VALUES lookups

- **Context.** On the embedded store, one-query multi-join aggregations over the whole graph (e.g.
  "organisations of the creators of outputs about COVID-19") took minutes: the planner orders the joins
  badly, and the union default graph repeats facts once per source graph (measured 1.33–1.39× per pattern).
  The same class of query timed out in the Cypher-vs-SPARQL comparison.
- **Choice.** Where an evaluation needs such answers (GraphRAG gold questions), compute them hop by hop:
  an anchored query for the first hop, then `VALUES`-batched indexed lookups for each further hop, with the
  final grouping in Python. Same answers; the COVID-19 case went from 116 s to 2.6 s.
- **Consequences.** Analytical workloads belong on the read replica or the property-graph projection; the
  write store serves anchored lookups well. A deduplicated "merged" view graph is the next step if
  whole-graph analytics must run on the write store.

## D-021 — LLM endpoint failures are absorbed and counted, never fatal

- **Context.** The local model server occasionally aborts a generation with HTTP 500 ("token repeat
  limit reached"). Long evaluations (agent, enrichment, GraphRAG) crashed mid-run on it.
- **Choice.** Every LLM call goes through `safe_complete` (or the agent's equivalent): a failure returns no
  result, increments an error counter that is reported with the metrics, and the caller degrades — the
  agent repairs or answers that it could not, enrichment proposes nothing for that record, GraphRAG records
  an empty answer, the judge returns "not faithful / not correct".
- **Consequences.** Failures lower the reported scores instead of stopping the run, and the error counts
  appear in the reports, so the cost of endpoint flakiness is visible.

## D-022 — GraphRAG seed linking and fan-out pruning

- **Context.** In the first full GraphRAG run, graph retrieval had the gold entities in its context for
  only 21 % of questions. On "organisations of the creators of <title>" it scored below vector retrieval
  (name recall 0.20 against 0.56). There were three measured causes:
  1. **Generic labels.** The seed linker ranks every label found inside the question. Short generic
     subject labels ("organisation", "measurements") scored as high as the quoted title and took the three
     seed slots.
  2. **Unresolved duplicates.** Each record has its own person node. One name had 167 nodes, so the
     three seed slots went to record-local copies without affiliations instead of the ORCID-identified
     person.
  3. **Pruning.** Neighbours were kept "most connected first", and ties were broken by IRI spelling. An
     article with 112 references (output IRIs sort first) lost all 5 of its creators.
- **Choice.** Two opt-in flags on `EntityIndex.mentions`, both used by GraphRAG retrieval, plus a new
  pruning rule:
  - `quoted_first`: quoted-phrase matches outrank substring matches.
  - `prefer_identified`: a matched name pulls in the entities with exactly that name that carry an ORCID
    or ROR, ranked just above it.
  - The hop expansion shares its fan-out budget round-robin across edge types (`_prune`). Inside each
    type, the most connected neighbours come first.
  - The agent keeps the old seed ranking for now. Changing it would change the agent's prompts and
    invalidate the recorded agent evaluation.
- **Consequences.**
  - Gold-in-context rose as follows (measured with `graph_context` over
    `data/eval/graphrag_questions.json`):

    | Questions | Before | After |
    |---|---|---|
    | All 50 | 0.21 | 0.54 |
    | Affiliations | 0.10 | 1.00 |
    | Title questions | 0.30 | 0.93 |

  - Retrieval stays at about 0.5 s per question.
  - Questions that need three hops (subject → output → person → organisation, and the reverse) still
    cannot reach the gold with `hops=2`. Raising `hops` or adding question-type-aware expansion is the next
    step.
  - The real fix for cause 2 is seeding through the entity-resolution linkset (`owl:sameAs` clusters)
    rather than through labels.
  - Applying both flags to the agent is a candidate for its next evaluation run.
- **Two evaluation bugs found while checking the re-run.**
  - The hybrid system had become identical to graph retrieval. The prompt keeps the first 12 passages,
    and the larger graph context filled all of them before the vector passages. Vector passages now come
    first.
  - Answer latency was measured as wall time, so answers replayed from the LLM cache reported about 0 s.
    It is now retrieval time plus the original model latency stored in the cache.

- **Held-out check.** The fixes were found on the 50 questions above, so they were re-tested on 49 new ones with the
  code unchanged. Gold-in-context rose from 0.21 to 0.52 there, so the gain is not specific to the questions it was
  developed on. RESULTS.md reports the held-out answer scores.

## D-023 — Keeping the image scan green

- **Context.** The first CI run failed the HIGH/CRITICAL image scan: the pinned base images and several
  Python libraries had published fixes.
- **Choice.** Upgrade the affected libraries and base images instead of suppressing findings. The API image
  also applies Debian's pending security updates at build time, and the web image drops the package
  managers bundled with Node, which the server never uses.
- **Consequences.** Builds of the API image are no longer byte-for-byte reproducible. New advisories will
  turn the scan red again over time; the fix is to refresh the pins.
