# Data sources: endpoints, terms and licences

Every source below is queried politely: a descriptive User-Agent with a contact email, per-source
token-bucket rate limits, exponential backoff with jitter on 429/5xx, conditional requests where the
server supports them, and on-disk caching of raw responses. Raw harvested data stays out of the repo;
only ~50-record fixtures per source are committed for offline tests.

| Source | Endpoint | Format(s) | Terms / licence | Notes |
|---|---|---|---|---|
| Zenodo OAI-PMH | `https://zenodo.org/oai2d` | `oai_dc`, `oai_datacite` | Metadata is CC0 (Zenodo terms of use). Rate limit verified from response headers: 30 requests/minute; we use 0.4 req/s. | Community sets (`user-<community>`) verified 2026-11-22 — see DECISIONS D-004; incremental via `from`; deleted records honoured. Resumption tokens expire after a few minutes. |
| DataCite REST | `https://api.datacite.org` | JSON:API (`datacite_json`) | DataCite metadata is CC0. Public API, fair-use rate limiting; cursor paging required for deep result sets. | Batched `doi:(…)` queries for the OAI-harvested DOIs, `updated` filter + `page[cursor]` for incremental runs, `affiliation=true` for ROR-identified affiliations (D-005). |
| Landing-page JSON-LD | record `url`s from DataCite | schema.org JSON-LD | Covered by each page's terms; we fetch a small sample (~300 pages) at ≤0.5 req/s and cache by content hash. | Only `<script type="application/ld+json">` blocks are extracted and stored. |
| GitHub raw files | `https://raw.githubusercontent.com/...` | `codemeta.json`, `CITATION.cff` | GitHub ToS permit API/raw access within rate limits. Raw files are fetched unauthenticated (D-006). File contents carry the repository's own licence; we store them as metadata evidence only. | `softwareRequirements` become dependency edges. |
| ORCID public API | `https://pub.orcid.org/v3.0` | JSON | Public data file / API under CC0. Public API limit ~24 req/s burst; we stay at 2 req/s. | Persons authority. |
| ROR API v2 | `https://api.ror.org/v2` | JSON | ROR data is CC0. Polite use requested (max ~2000 req / 5 min). | Organisations authority incl. affiliation matching. |
| Wikidata SPARQL | `https://query.wikidata.org/sparql` | SPARQL JSON | Data CC0; WDQS etiquette requires a descriptive User-Agent and modest query rates (we use 0.5 req/s, simple lookups). | ROR→Wikidata links, software/subject links. |
| UNESCO Thesaurus | `https://vocabularies.unesco.org/exports/thesaurus/latest/unesco-thesaurus.ttl` | SKOS Turtle | CC-BY-SA 3.0 IGO. Attribution required: "UNESCO Thesaurus, © UNESCO". Share-alike applies to derived vocabularies, not to records merely linked to concepts. | Loaded as its own named graph with licence recorded in the graph's provenance. |

No source above forbids harvesting metadata for a research knowledge graph. If a scoped community's
terms differ (e.g. restricted Zenodo communities), those records are excluded by configuration.
