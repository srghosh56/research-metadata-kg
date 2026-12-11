# RDF vs property graph: trade-offs seen in this project

The graph exists twice: as RDF in Oxigraph (system of record) and as a Neo4j property-graph projection
(`kg project run`). Eleven of the twelve Cypher queries in `queries/cypher/pairs.yaml` have SPARQL twins whose results
must agree (`kg project compare`, and a testcontainers test).

## What each model does well here

| Concern | RDF + SPARQL (Oxigraph) | Property graph + Cypher (Neo4j) |
|---|---|---|
| Identity across sources | Global IRIs; ORCID/ROR/DOI-based IRIs merge records from different sources by construction | Needs an explicit key (`iri` property + uniqueness constraint); merging is a load-time `MERGE` |
| Schema and semantics | OWL ontology, `owl:sameAs`, inverse/transitive properties, OWL 2 RL inferences | No standard semantics; meaning lives in conventions and application code |
| Validation | SHACL shapes, standard and portable | Constraints (uniqueness, existence, types) are product-specific |
| Provenance | Named graph per record + PROV-O on the graph itself; deleting a record is `DROP GRAPH` | Provenance must be modelled as properties or extra nodes; no native "statement about a statement" scope |
| Multi-valued / multilingual literals | Language-tagged literals, many values per property | Lists of strings; language tags must be modelled by hand |
| Paths | Property paths (`dependsOn+`) answer reachability but cannot return the path | Variable-length patterns return the path itself (`p = (a)-[:DEPENDS_ON*1..]->(b)`) |
| Edge properties | Need reification, RDF-star or n-ary nodes | First-class: `RELATED_TO {link: 'isVersionOf'}` |
| Graph algorithms | Not part of SPARQL; export to networkx | GDS library (Enterprise/plugin) or export; Community has no built-in centrality |
| Developer ergonomics | Verbose IRIs, prefixes | Compact, readable patterns for traversal-heavy apps |

## Choices made in the projection

- **Typed outputs collapse to one label.** RDF lets a node be `rmkg:OtherOutput` (from oai_dc) and
  `rmkg:Dataset` (from DataCite) at once; the projection keeps one `Output` node with the most specific
  `kind`. One of the twelve queries has no SPARQL twin for this reason (documented in the pairs
  file).
- **Generic relations keep their type as a property.** `RELATED_TO {link}` carries `supplementTo`,
  `references`, `newVersionOf`, `isVersionOf`; the dependency, derivation and part-of relations get their
  own relationship types because impact analysis and traversal use them most.
- **Inferred triples are projected.** `PART_OF` includes `hasPart` asserted in the other direction, so
  the projection reflects the RDF graph after reasoning rather than raw source statements.
- **The projection is disposable.** It is rebuilt from the RDF graph; nothing is written back.

## When to use which

Keep the RDF store as the integration and system-of-record layer when identifiers, provenance,
validation and standards-based exchange (DCAT, schema.org, SKOS) matter. Project to a property graph
for traversal-heavy product features, path display, and graph-algorithm workloads. For the collaboration
analytics here, networkx over a SPARQL extract was enough; Neo4j Community has no built-in centrality or
community detection without the GDS plugin.
