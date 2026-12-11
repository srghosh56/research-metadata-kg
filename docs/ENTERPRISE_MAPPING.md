# Enterprise and industrial mapping

Every part of this project maps onto an enterprise or industrial knowledge graph — products, parts and
assemblies, suppliers, engineering change orders (ECOs) and quality events fed from PLM, ERP and MES
systems. The domain changes; the engineering problems do not.

## Concept mapping

| Research metadata (this project) | Industrial / enterprise equivalent |
|---|---|
| Research output (dataset, software, publication) | Product, part, assembly, document (drawing, spec, test report) |
| Version (`newVersionOf`, `isVersionOf` concept DOI) | Part revision / product version; master part vs revision |
| `isPartOf` / `hasPart` (transitive) | Bill of materials (BOM) — assemblies, sub-assemblies, components |
| `dependsOn` (transitive) | Component/material dependency; software-in-product dependency; tooling |
| `derivedFrom` | Variant derived from a base design; material lot derived from a batch |
| Creator / person (ORCID) | Engineer, approver, operator (employee ID) |
| Organisation (ROR) | Supplier, plant, business unit (DUNS / LEI / internal vendor ID) |
| Subject (SKOS, UNESCO) | Product taxonomy, ECLASS / UNSPSC classification, failure-mode taxonomy |
| Licence (SPDX) | Export-control class, contract terms, compliance status (RoHS, REACH) |
| Curation suggestion | Proposed master-data change awaiting a data steward |
| Change-impact analysis | ECO impact: which assemblies, products, suppliers and documents a change touches |
| Quality score / SHACL | Master-data quality rules (mandatory attributes, valid codes, cardinalities) |
| Anomaly detection | Feed monitoring: a plant's MES stops sending a field; a supplier file doubles in size |

## Sources

| Here | There | Shared lesson |
|---|---|---|
| OAI-PMH, DataCite REST (incremental by datestamp / cursor) | PLM exports, ERP change pointers / CDC streams, MES event logs | Incremental by high-water mark plus content hashes; deletions must flow through |
| Two formats for the same record (oai_dc vs DataCite) | The same part in PLM (engineering view) and ERP (manufacturing view) | One canonical IRI per real-world thing; per-source named graphs keep each view's provenance |
| Zenodo writing ORCIDs into the affiliation field | Supplier IDs in free-text fields, units in the value column | Per-field mapping tests on recorded real samples; reject identifier-shaped junk |
| Crosswalk YAML per format | Mapping specs per source system | New source = new mapping file, not new code; documentation generated from the mapping |

## Change-impact: an ECO example

An engineering change to part `P-1042` rev C. The same breadth-first walk with explaining paths answers:

- **Ring 1 — structural:** assemblies containing it (`isPartOf+`), products depending on those
  assemblies, derived variants, other revisions of the same master part (sibling versions), documents and
  test reports that reference it.
- **Ring 2 — organisational:** suppliers of the part and of sibling parts, plants producing the affected
  assemblies, engineers who authored related changes.

Each affected item carries the path ("P-1042 → partOf → A-77 → partOf → Product X"), which is what a
change-control board needs to approve or reject.

## The agent and the human loop

Planners ask "which products use components from supplier S that are on allocation?" in natural language;
the agent answers with generated, guarded SPARQL and cites the parts. Change requests ("set supplier S as
alternate for part P") become pending master-data change proposals for a data steward — the same
`propose_curation` pattern: the model never writes master data.

## What changes at 1000× scale

| Concern | This project | At 1000× (tens of billions of triples, hundreds of sources) |
|---|---|---|
| Bulk loading | Named-graph replace per record | Bulk loaders (Oxigraph `bulk_load`, Virtuoso bulk loader, cloud store import) for initial loads; per-record replace only for deltas |
| Harvesting | One process per source, token buckets | Partitioned harvests (by source × date window × shard), a work queue, back-pressure, per-source SLAs |
| Entity resolution | In-memory blocking and pairwise scoring | Distributed blocking (Spark/Flink), learned blocking keys, incremental clustering, golden-record service |
| Reasoning | OWL 2 RL materialisation of IRI-valued triples | Rule subsets materialised incrementally; query-time reasoning for the rest; never materialise `sameAs` (canonicalise) |
| Query serving | Embedded Oxigraph + QLever replica | Clustered store, read replicas per workload, result caches, query cost limits per tenant |
| Search | In-process BM25 + MiniLM | OpenSearch/Elasticsearch cluster, ANN indexes, re-ranking |
| Access control | API keys for curation writes | Named-graph or attribute-based access control (supplier data visible only to its buyers), audit logs |
| Governance | SHACL shapes in the repo, curation queue | Data contracts per source, ownership per domain, change review of shapes and mappings, lineage to the source system record |
| Operations | Compose profiles, kind | Kubernetes with autoscaling, per-stage SLOs, on-call runbooks, cost monitoring |
