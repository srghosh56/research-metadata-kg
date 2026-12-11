# Triple stores: write store, read replica, and the next step up

| Role | Engine | Why |
|---|---|---|
| System of record (writes) | **Oxigraph** (embedded via pyoxigraph, or the server in the `core` profile) | Transactional SPARQL 1.1 Update and the Graph Store Protocol make "replace one named graph per record" a single, idempotent operation; it embeds in Python for tests and laptops and runs as a small server in Compose. |
| Read replica (analytics, heavy reads) | **QLever** (`qlever` profile, `deploy/qlever/Qleverfile`) | Builds a compressed, read-optimised index from the N-Quads dump and answers large joins and aggregations fast; updates are a rebuild (or its limited update support), which suits a periodically refreshed replica, not a write store. |
| Larger scale | Virtuoso, GraphDB, Stardog, Amazon Neptune, or a commercial knowledge-graph platform | Clustering, fine-grained access control, reasoning at scale, enterprise operations and support. |

## How the replica is fed

1. `uv run kg load dump` writes an N-Quads dump of every named graph (provenance included).
2. QLever indexes it (`qlever index` with the Qleverfile, `FORMAT = nq`), keeping named graphs.
3. `uv run kg load compare-replica --url http://localhost:7001` runs the 25 example queries on both
   engines, checks that the result sets are equal, and records median/p95 latency
   (`data/eval/replica_comparison.json`).

The replica is eventually consistent by design: it reflects the last dump. Queries that must see the
latest curation decision go to the write store.

## Why not one engine for everything

- Write path and read path have opposite optimisations: small, frequent, transactional graph replacements
  versus large scans over a compressed, sorted index.
- Isolation: analytical queries on the replica cannot slow down loading or the API's guarded endpoint.
- The dump is also the backup and the hand-off format; rebuilding the replica exercises it continuously.

## Where Virtuoso or a commercial platform fits

At roughly 1000x this slice (billions of triples, many writers, per-tenant access control), the
choice moves to a clustered store: Virtuoso (column store, SQL/SPARQL, mature bulk loader), GraphDB or
Stardog (reasoning and access control), or a managed service. The pipeline's contracts stay the same:
named graph per record, PROV-O lineage, SHACL gates, SPARQL as the query interface.

## Status in this repository

CI starts QLever on the fixture graph and runs the comparison (`scripts/profile_test.sh qlever`). Currently
**16 of the 25** example queries return the same results as Oxigraph, so the replica is experimental. Some
differences are expected: Oxigraph's union default graph repeats a fact once per source graph, which changes row
counts. The rest have not been investigated. Latency on the full slice has not been measured.
