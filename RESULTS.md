# Results

All numbers below come from the default slice harvested on 2026-11-22 and processed on 2026-11-23, and
are produced by scripts in this repository. The tables between the markers are regenerated with:

```bash
uv run kg eval report --out RESULTS.md
```

Each table states the command that produced its underlying data. The analysis text outside the markers
refers only to numbers shown in those tables. Machine: Apple-silicon laptop; embedded
Oxigraph and SQLite, without Docker. Python runs on the CPU.

## Summary of the slice

- **31,235 active records** from 8 Zenodo communities in two OAI-PMH formats, DataCite, 300 landing
  pages and 30 CodeMeta/CFF files; **no harvest failures**.
- DataCite returned 9,073 of the 10,876 DOIs seen via OAI-PMH. Of the 1,803 it did not return, 1,802 are
  publisher (Crossref) DOIs that DataCite does not hold; one Zenodo DOI (`10.5281/zenodo.5831924`) was not
  returned. (Computed by comparing the record-state tables; see docs/DECISIONS.md D-005.)
- After the second, incremental pipeline run, 31,233 mapped records were checked: **1 record** is
  quarantined (no creator) and **31,232** pass.

<!-- generated:start (kg eval report --out RESULTS.md) -->

### Harvest (first full run per source)

Command: `uv run kg harvest run --slice default` (then `kg eval report`).

| source | fetched | new | failed | seconds | active records now |
|---|---|---|---|---|---|
| codemeta | 30 | 17 | 0 | 327.362 | 30 |
| datacite | 9073 | 9073 | 0 | 177.528 | 9073 |
| landing_jsonld | 300 | 300 | 0 | 602.085 | 300 |
| zenodo_oai:user-astropy:oai_datacite | 47 | 47 | 0 | 2.242 | 47 |
| zenodo_oai:user-astropy:oai_dc | 47 | 47 | 0 | 1.896 | 47 |
| zenodo_oai:user-covid-19:oai_datacite | 3819 | 3819 | 0 | 191.058 | 3819 |
| zenodo_oai:user-covid-19:oai_dc | 3819 | 3819 | 0 | 194.441 | 3819 |
| zenodo_oai:user-eu:oai_datacite | 6000 | 6000 | 0 | 307.2 | 6000 |
| zenodo_oai:user-eu:oai_dc | 6000 | 6000 | 0 | 303.696 | 6000 |
| zenodo_oai:user-nfdi4ing:oai_datacite | 243 | 243 | 0 | 13.733 | 243 |
| zenodo_oai:user-nfdi4ing:oai_dc | 243 | 243 | 0 | 12.421 | 243 |
| zenodo_oai:user-openaire:oai_datacite | 551 | 551 | 0 | 27.861 | 551 |
| zenodo_oai:user-openaire:oai_dc | 551 | 551 | 0 | 29.803 | 551 |
| zenodo_oai:user-pyopensci:oai_datacite | 72 | 72 | 0 | 3.88 | 72 |
| zenodo_oai:user-pyopensci:oai_dc | 72 | 72 | 0 | 3.472 | 72 |
| zenodo_oai:user-ropensci:oai_datacite | 28 | 28 | 0 | 1.705 | 28 |
| zenodo_oai:user-ropensci:oai_dc | 28 | 28 | 0 | 1.805 | 28 |
| zenodo_oai:user-rse:oai_datacite | 156 | 156 | 0 | 8.004 | 156 |
| zenodo_oai:user-rse:oai_dc | 156 | 156 | 0 | 8.054 | 156 |

Active records across sources: **31235**.

### Pipeline stages (latest run)

Command: `uv run kg pipeline run --skip-harvest`.

| stage | run | seconds | counts |
|---|---|---|---|
| validate | 5d154b4828cc | 131.4 | {"checked": 31233, "quarantined": 1, "warnings": 15723} |
| load | 5d154b4828cc | 167.8 | {"graphs_loaded": 15, "graphs_unchanged": 31217, "graphs_removed": 0, "added": 559, "removed": 0} |

### Validation and quality

Command: `uv run kg validate run`.

Records checked: **31233**, quarantined (SHACL violations): **1**, warnings: **15723**.

| source | records scored | mean quality (0-1) |
|---|---|---|
| codemeta | 27 | 0.473 |
| datacite | 9073 | 0.777 |
| landing_jsonld | 300 | 0.749 |
| zenodo_oai__user-astropy__oai_datacite | 47 | 0.859 |
| zenodo_oai__user-astropy__oai_dc | 47 | 0.671 |
| zenodo_oai__user-covid-19__oai_datacite | 3819 | 0.78 |
| zenodo_oai__user-covid-19__oai_dc | 3819 | 0.679 |
| zenodo_oai__user-eu__oai_datacite | 6000 | 0.76 |
| zenodo_oai__user-eu__oai_dc | 6000 | 0.689 |
| zenodo_oai__user-nfdi4ing__oai_datacite | 243 | 0.86 |
| zenodo_oai__user-nfdi4ing__oai_dc | 243 | 0.708 |
| zenodo_oai__user-openaire__oai_datacite | 551 | 0.825 |
| zenodo_oai__user-openaire__oai_dc | 551 | 0.721 |
| zenodo_oai__user-pyopensci__oai_datacite | 72 | 0.786 |
| zenodo_oai__user-pyopensci__oai_dc | 72 | 0.665 |
| zenodo_oai__user-ropensci__oai_datacite | 28 | 0.781 |
| zenodo_oai__user-ropensci__oai_dc | 28 | 0.636 |
| zenodo_oai__user-rse__oai_datacite | 156 | 0.839 |
| zenodo_oai__user-rse__oai_dc | 156 | 0.739 |

Most frequent SHACL results:

| severity | message | count |
|---|---|---|
| warning | Output has no subject. | 11244 |
| warning | Output has no (recognised) licence IRI. | 3496 |
| warning | Output has no description. | 983 |
| violation | Every research output needs at least one creator. | 1 |

### Entity resolution (ORCID masking)

Command: `uv run kg link eval` (writes data/eval/entity_resolution.json).

| measure | value |
|---|---|
| views_total | 116144 |
| views_with_orcid | 33067 |
| distinct_orcids | 9581 |
| pairs_without_blocking | 546696711 |
| pairs_with_blocking | 652109 |
| blocking_reduction | 0.9988 |
| gold_positive_pairs_all | 713754 |
| gold_positive_pairs_in_blocks | 649246 |
| blocking_recall_ceiling | 0.91 |
| train_pairs | 291416 |
| test_pairs | 394573 |
| test_positives | 392830 |
| test_pairs_cross_output | 386586 |
| person_pairs | 3596 |
| person_pair_positives | 3575 |

#### Person-pair level (one representative pair per distinct pair of people)

| matcher | threshold | P | R | F1 | TP | FP | FN |
|---|---|---|---|---|---|---|---|
| rule | 0.5 | 0.995 | 0.998 | 0.997 | 3569 | 19 | 6 |
| rule | 0.6 | 0.995 | 0.992 | 0.994 | 3548 | 18 | 27 |
| rule | 0.7 | 0.995 | 0.961 | 0.978 | 3434 | 17 | 141 |
| rule | 0.75 | 0.996 | 0.94 | 0.967 | 3362 | 15 | 213 |
| rule | 0.8 | 0.996 | 0.92 | 0.956 | 3289 | 14 | 286 |
| rule | 0.85 | 0.996 | 0.889 | 0.94 | 3179 | 13 | 396 |
| rule | 0.9 | 0.996 | 0.843 | 0.913 | 3013 | 11 | 562 |
| rule | 0.95 | 0.996 | 0.758 | 0.861 | 2710 | 10 | 865 |
| logreg | 0.5 | 0.995 | 0.998 | 0.997 | 3569 | 18 | 6 |
| logreg | 0.6 | 0.995 | 0.996 | 0.996 | 3561 | 18 | 14 |
| logreg | 0.7 | 0.995 | 0.996 | 0.995 | 3560 | 18 | 15 |
| logreg | 0.75 | 0.995 | 0.994 | 0.995 | 3555 | 18 | 20 |
| logreg | 0.8 | 0.995 | 0.994 | 0.994 | 3553 | 18 | 22 |
| logreg | 0.85 | 0.995 | 0.994 | 0.994 | 3553 | 18 | 22 |
| logreg | 0.9 | 0.995 | 0.976 | 0.985 | 3490 | 18 | 85 |
| logreg | 0.95 | 0.995 | 0.974 | 0.984 | 3481 | 18 | 94 |
| gboost | 0.5 | 0.995 | 0.995 | 0.995 | 3557 | 18 | 18 |
| gboost | 0.6 | 0.998 | 0.992 | 0.995 | 3545 | 8 | 30 |
| gboost | 0.7 | 0.998 | 0.992 | 0.995 | 3545 | 8 | 30 |
| gboost | 0.75 | 0.998 | 0.991 | 0.995 | 3544 | 8 | 31 |
| gboost | 0.8 | 0.998 | 0.991 | 0.995 | 3544 | 8 | 31 |
| gboost | 0.85 | 0.998 | 0.99 | 0.994 | 3540 | 7 | 35 |
| gboost | 0.9 | 0.998 | 0.99 | 0.994 | 3540 | 7 | 35 |
| gboost | 0.95 | 0.998 | 0.99 | 0.994 | 3539 | 7 | 36 |

#### All test mention pairs

| matcher | threshold | P | R | F1 | TP | FP | FN |
|---|---|---|---|---|---|---|---|
| rule | 0.5 | 0.996 | 0.981 | 0.988 | 385272 | 1727 | 7558 |
| rule | 0.6 | 0.996 | 0.968 | 0.982 | 380400 | 1699 | 12430 |
| rule | 0.7 | 0.998 | 0.775 | 0.873 | 304556 | 479 | 88274 |
| rule | 0.75 | 0.999 | 0.718 | 0.835 | 281878 | 307 | 110952 |
| rule | 0.8 | 0.999 | 0.704 | 0.826 | 276606 | 215 | 116224 |
| rule | 0.85 | 0.999 | 0.601 | 0.75 | 235999 | 138 | 156831 |
| rule | 0.9 | 1.0 | 0.525 | 0.688 | 206161 | 89 | 186669 |
| rule | 0.95 | 1.0 | 0.471 | 0.64 | 184843 | 88 | 207987 |
| logreg | 0.5 | 0.996 | 1.0 | 0.998 | 392718 | 1725 | 112 |
| logreg | 0.6 | 0.996 | 1.0 | 0.998 | 392699 | 1725 | 131 |
| logreg | 0.7 | 0.996 | 1.0 | 0.998 | 392689 | 1723 | 141 |
| logreg | 0.75 | 0.996 | 1.0 | 0.998 | 392682 | 1723 | 148 |
| logreg | 0.8 | 0.996 | 1.0 | 0.998 | 392652 | 1723 | 178 |
| logreg | 0.85 | 0.996 | 1.0 | 0.998 | 392640 | 1723 | 190 |
| logreg | 0.9 | 0.996 | 0.999 | 0.997 | 392302 | 1723 | 528 |
| logreg | 0.95 | 0.996 | 0.998 | 0.997 | 392081 | 1721 | 749 |
| gboost | 0.5 | 0.996 | 1.0 | 0.998 | 392659 | 1643 | 171 |
| gboost | 0.6 | 0.996 | 0.999 | 0.998 | 392627 | 1563 | 203 |
| gboost | 0.7 | 0.996 | 0.999 | 0.998 | 392579 | 1561 | 251 |
| gboost | 0.75 | 0.996 | 0.999 | 0.998 | 392576 | 1561 | 254 |
| gboost | 0.8 | 0.996 | 0.999 | 0.998 | 392552 | 1561 | 278 |
| gboost | 0.85 | 0.996 | 0.999 | 0.998 | 392542 | 1559 | 288 |
| gboost | 0.9 | 0.996 | 0.999 | 0.998 | 392541 | 1559 | 289 |
| gboost | 0.95 | 0.996 | 0.999 | 0.998 | 392517 | 1559 | 313 |

#### Test mention pairs not sharing an output

| matcher | threshold | P | R | F1 | TP | FP | FN |
|---|---|---|---|---|---|---|---|
| rule | 0.5 | 0.996 | 0.98 | 0.988 | 377377 | 1635 | 7558 |
| rule | 0.6 | 0.996 | 0.968 | 0.982 | 372506 | 1607 | 12429 |
| rule | 0.7 | 0.999 | 0.771 | 0.87 | 296666 | 391 | 88269 |
| rule | 0.75 | 0.999 | 0.712 | 0.832 | 274093 | 223 | 110842 |
| rule | 0.8 | 1.0 | 0.699 | 0.822 | 268905 | 133 | 116030 |
| rule | 0.85 | 1.0 | 0.593 | 0.745 | 228437 | 57 | 156498 |
| rule | 0.9 | 1.0 | 0.516 | 0.681 | 198789 | 8 | 186146 |
| rule | 0.95 | 1.0 | 0.462 | 0.632 | 177919 | 8 | 207016 |
| logreg | 0.5 | 0.996 | 1.0 | 0.998 | 384826 | 1641 | 109 |
| logreg | 0.6 | 0.996 | 1.0 | 0.998 | 384822 | 1641 | 113 |
| logreg | 0.7 | 0.996 | 1.0 | 0.998 | 384812 | 1639 | 123 |
| logreg | 0.75 | 0.996 | 1.0 | 0.998 | 384810 | 1639 | 125 |
| logreg | 0.8 | 0.996 | 1.0 | 0.998 | 384780 | 1639 | 155 |
| logreg | 0.85 | 0.996 | 1.0 | 0.998 | 384768 | 1639 | 167 |
| logreg | 0.9 | 0.996 | 0.999 | 0.998 | 384696 | 1639 | 239 |
| logreg | 0.95 | 0.996 | 0.999 | 0.997 | 384543 | 1639 | 392 |
| gboost | 0.5 | 0.996 | 1.0 | 0.998 | 384771 | 1559 | 164 |
| gboost | 0.6 | 0.996 | 1.0 | 0.998 | 384765 | 1559 | 170 |
| gboost | 0.7 | 0.996 | 0.999 | 0.998 | 384717 | 1559 | 218 |
| gboost | 0.75 | 0.996 | 0.999 | 0.998 | 384714 | 1559 | 221 |
| gboost | 0.8 | 0.996 | 0.999 | 0.998 | 384690 | 1559 | 245 |
| gboost | 0.85 | 0.996 | 0.999 | 0.998 | 384689 | 1557 | 246 |
| gboost | 0.9 | 0.996 | 0.999 | 0.998 | 384688 | 1557 | 247 |
| gboost | 0.95 | 0.996 | 0.999 | 0.998 | 384664 | 1557 | 271 |

### Reasoning: competency questions with vs without OWL 2 RL inference

Command: `uv run kg reason run && uv run kg eval cq-inference`.

| competency question | rows without inference | rows with inference | changed |
|---|---|---|---|
| cq01_all_datasets | 3598 | 3598 |  |
| cq02_outputs_by_type | 4 | 4 |  |
| cq03_top_organisations | 11261 | 11261 |  |
| cq04_people_across_orgs | 1499 | 1499 |  |
| cq05_software_without_licence | 612 | 612 |  |
| cq06_datasets_by_subject | 0 | 0 |  |
| cq07_transitive_dependencies | 0 | 0 |  |
| cq08_reverse_dependencies | 0 | 0 |  |
| cq09_version_chain | 0 | 0 |  |
| cq10_collection_members | 123 | 670 | yes |
| cq11_derived_outputs | 0 | 0 |  |
| cq12_coauthor_pairs | 940071 | 940071 |  |
| cq13_supplements | 1754 | 1754 |  |
| cq14_outputs_per_year | 39 | 39 |  |
| cq15_missing_descriptions | 38 | 38 |  |
| cq16_subject_usage | 20704 | 20704 |  |
| cq17_graph_of_entity | 0 | 0 |  |
| cq18_graph_provenance | 62449 | 62449 |  |
| cq19_org_people_counts | 11261 | 11261 |  |
| cq20_citation_pairs | 48 | 48 |  |

### Agent (NL→SPARQL)

Command: `uv run kg eval agent` — model `mistral:latest`, 60 questions.

| context | EX strict % | EX lenient % | valid % | repaired % | median s | p95 s | LLM calls | tokens | LLM errors |
|---|---|---|---|---|---|---|---|---|---|
| none | 8.3 | 8.3 | 25.0 | 95.0 | 27.259 | 50.342 | 4.62 | 2668.9 | 8 |
| ontology | 13.3 | 13.3 | 35.0 | 90.0 | 27.203 | 122.901 | 4.67 | 7358.9 | 1 |
| full | 26.7 | 28.3 | 65.0 | 50.0 | 19.858 | 64.571 | 3.95 | 6311.6 | 0 |

By difficulty:

| context | level | n | EX strict % | EX lenient % |
|---|---|---|---|---|
| none | easy | 20 | 15.0 | 15.0 |
| none | medium | 20 | 0.0 | 0.0 |
| none | hard | 20 | 10.0 | 10.0 |
| ontology | easy | 20 | 30.0 | 30.0 |
| ontology | medium | 20 | 0.0 | 0.0 |
| ontology | hard | 20 | 10.0 | 10.0 |
| full | easy | 20 | 50.0 | 50.0 |
| full | medium | 20 | 25.0 | 25.0 |
| full | hard | 20 | 5.0 | 10.0 |

Tool-selection accuracy: **100.0%**; refusal accuracy on 10 out-of-scope prompts: **90.0%**.

### Impact examples

Command: `uv run kg eval impact-examples` (depth 3).

#### Multiplexed histology of COVID-19 post-mortem lung samples - Single-cell Mean Fluorescence Intensities

`https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.7473756` — 27 affected entities (ring 1: 27, ring 2: 0); first-hop link types: dependsOn 27.

| ring | hops | score | path | affected entity |
|---|---|---|---|---|
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - CONTROL C |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - Clinical  |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - CONROL CA |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - CONROL CA |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - CONROL CA |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - CONROL CA |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - ACUTE CAS |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - CONTROL C |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - CONTROL C |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - CONTROL C |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - CONTROL C |
| 1 | 1 | 1.0 | dependsOn | Multiplexed histology of COVID-19 post-mortem lung samples - CHRONIC C |

#### Flowminder/FlowKit: 1.10.0

`https://w3id.org/rmkg/id/output/doi/10.5281%2Fzenodo.3873357` — 115 affected entities (ring 1: 115, ring 2: 0); first-hop link types: siblingVersion 114, supplementedBy 1.

| ring | hops | score | path | affected entity |
|---|---|---|---|---|
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.19.0 |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: flowpyter_task now in flowkit |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.20.0 |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.21.0 |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.21.1 |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.22.0 |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.23.0 |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.24.0 |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.25.0 |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.26.0 |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.27.0 |
| 1 | 1 | 0.7 | siblingVersion | Flowminder/FlowKit: 1.28.0 |

### Hybrid search (BM25 vs dense vs RRF hybrid)

Command: `uv run kg index run --full && uv run kg index eval` — 50 queries (see data/eval/search_queries.json).

| mode | queries | R@1 | R@5 | R@10 | MRR | NDCG@10 |
|---|---|---|---|---|---|---|
| bm25 | known-item | 0.86 | 0.96 | 0.96 | 0.913 | 0.925 |
| bm25 | subject | 0.058 | 0.301 | 0.515 | 0.662 | 0.566 |
| bm25 | all | 0.459 | 0.63 | 0.737 | 0.788 | 0.746 |
| dense | known-item | 0.7 | 0.8 | 0.92 | 0.768 | 0.803 |
| dense | subject | 0.033 | 0.081 | 0.149 | 0.381 | 0.193 |
| dense | all | 0.366 | 0.44 | 0.535 | 0.574 | 0.498 |
| hybrid | known-item | 0.78 | 0.92 | 0.96 | 0.849 | 0.876 |
| hybrid | subject | 0.033 | 0.194 | 0.354 | 0.505 | 0.389 |
| hybrid | all | 0.406 | 0.557 | 0.657 | 0.677 | 0.633 |

### Property-graph projection

Command: `uv run kg project run && uv run kg project compare` (Neo4j 5.26.4 Community; SPARQL on embedded Oxigraph).

| query | Cypher rows | Cypher ms | SPARQL rows | SPARQL ms | equal |
|---|---|---|---|---|---|
| count_outputs | 1 | 493.5 | 1 | 531.9 | yes |
| outputs_by_kind | 4 | 74.0 | — | no twin | — |
| count_people | 1 | 56.3 | 1 | 127.9 | yes |
| count_orgs_ror | 1 | 47.1 | 1 | 564.0 | yes |
| created_edges | 1 | 179.9 | 1 | 4073.1 | yes |
| affiliation_edges | 1 | 112.5 | 1 | 234295.2 | yes |
| top_orgs | 5 | 570.8 | — | timeout 300 s | — |
| dependency_closure | 58 | 2135.4 | 58 | 5893.9 | yes |
| derived_count | 1 | 284.5 | 1 | 44.4 | yes |
| software_without_licence_subject | 5 | 828.3 | 5 | 575.0 | yes |
| coauthor_pairs_top | 5 | 9054.6 | — | timeout 300 s | — |
| version_siblings | 3 | 442.6 | 3 | 3509.4 | yes |

Collaboration network — command: `uv run kg project analytics`.

| measure | value |
|---|---|
| nodes | 70859 |
| edges | 396707 |
| isolated_people | 4814 |
| components | 14068 |
| largest_component_nodes | 2901 |
| largest_component_share | 0.041 |
| communities | 36 |
| modularity | 0.603 |
| betweenness_sample_k | 500 |

Top betweenness (sampled):

| person | betweenness |
|---|---|
| Thanasis Vergoulis | 0.2505 |
| Serafeim Chatzopoulos | 0.1498 |
| Alessia Bardi | 0.1491 |
| Paolo MANGHI | 0.138 |
| André Vieira | 0.1214 |
| Manola | 0.1038 |
| MIriam Baglioni | 0.0783 |
| Pedro Principe | 0.0774 |

### Subject enrichment

Command: `uv run kg enrich eval` — 60 subject labels, 3235 training / 683 held-out records (split by title group), LLM sample 100, model `mistral:latest`.

| approach | P@1 | R@1 | P@3 | R@3 | subjects emitted | precision of emitted |
|---|---|---|---|---|---|---|
| (a) classifier, all held-out | 0.865 | 0.554 | 0.542 | 0.839 | 5.0 | 0.391 |
| (a) classifier, LLM sample | 0.86 | 0.505 | 0.573 | 0.819 | 5.0 | 0.414 |
| (b) LLM choice, LLM sample | 0.5 | 0.251 | 0.287 | 0.377 | 1.57 | 0.373 |
| (c) classifier + LLM verify, LLM sample | 0.39 | 0.208 | 0.24 | 0.314 | 1.33 | 0.294 |

### GraphRAG vs vector RAG

Command: `uv run kg graphrag eval` — 50 templated questions (gold by SPARQL), model `mistral:latest`.

| system | correctness (gold-name recall) | gold in context | citation precision (context) | citation precision (gold) | faithful (LLM judge) | median s | tokens |
|---|---|---|---|---|---|---|---|
| vector | 0.28 | 0.0 | 0.993 | 0.0 | 0.64 | 7.54 | 1581.74 |
| graph | 0.66 | 0.536 | 1.0 | 0.0 | 0.86 | 13.47 | 2228.02 |
| hybrid | 0.619 | 0.536 | 1.0 | 0.0 | 0.82 | 12.84 | 2224.4 |

Correctness (gold-name recall) by question template:

| template | vector | graph | hybrid |
|---|---|---|---|
| affiliations | 0.139 | 0.868 | 0.866 |
| coauthors | 0.5 | 0.933 | 0.8 |
| orgs_by_subject | 0.1 | 0.267 | 0.367 |
| orgs_of_output | 0.563 | 0.7 | 0.53 |
| subjects_by_org | 0.1 | 0.533 | 0.533 |

Free-form questions judged correct by the LLM judge (uncalibrated until docs/labels/graphrag_judge.csv is labelled): vector 0.667, graph 0.6, hybrid 0.8

### QLever read replica

Not measured on the full slice. Run `uv run kg load dump`, index with deploy/qlever/Qleverfile, then `uv run kg load compare-replica`.

### Anomaly detection

Command: `uv run kg anomalies eval` — weekly replay of the slice per source datacite: 146 weeks, zenodo_oai:oai_dc: 93 weeks; flags on the clean history: robust_z 44, isolation_forest 13.

| detector | incident | trials | incidents detected | point precision | point recall | mean delay (weeks) |
|---|---|---|---|---|---|---|
| robust_z | field_dropped | 6 | 6 | 0.16 | 1.0 | 0.0 |
| robust_z | volume_spike | 6 | 4 | 0.116 | 0.667 | 0.0 |
| robust_z | licence_renamed | 6 | 6 | 0.151 | 0.917 | 0.0 |
| isolation_forest | field_dropped | 6 | 6 | 0.282 | 0.458 | 1.17 |
| isolation_forest | volume_spike | 6 | 0 | 0.0 | 0.0 | None |
| isolation_forest | licence_renamed | 6 | 6 | 0.359 | 0.583 | 0.67 |

<!-- generated:end -->

## Analysis

### Harvesting and incrementality
Every source harvested without failures. The OAI-PMH harvest is bound by Zenodo's published limit of 30
requests per minute (we use 0.4 req/s). The second pipeline run is the incremental case: the load stage
re-wrote only the graphs whose mapped content changed and left the rest untouched (see "Pipeline stages").

### Quality
Mean quality is consistently higher for the DataCite views of a record than for its Dublin Core view
of the same record (e.g. Zenodo `oai_datacite` vs `oai_dc` per community), because DataCite carries
ORCIDs, ROR affiliations, typed relations and SPDX licences that `oai_dc` cannot express. The dominant
SHACL findings are warnings — records without subjects and without a recognised licence — not violations.
CodeMeta/CFF files score lowest: they rarely carry a DOI and creators' ORCIDs.

### Entity resolution
Evaluation masks ORCIDs on identifier-bearing person mentions, splits *people* 50/50 into train and test
(no person appears on both sides), and scores pairs within the test half.

- **Blocking.** Blocking reduces comparisons by more than 99.8% at the recall ceiling shown in the table.
  The blocking keys tolerate swapped name order ("Vergoulis Thanasis" vs "Thanasis Vergoulis"), which a
  first family-name-only key missed (docs/DECISIONS.md D-017).
- **Pair-level numbers are dominated by repeated mentions.** People who appear in many versions of one
  record produce hundreds of thousands of same-person pairs, so precision over mention pairs is near 1
  for any matcher. The **person-pair table** (one representative pair per distinct pair of people) is the
  meaningful view: almost all blocked candidates with shared context are the same person, and the
  question is how many of the few *different-people* pairs each matcher wrongly merges at what recall
  cost. The learned matchers keep recall near 0.99 while the rule matcher loses recall quickly as its
  threshold rises; gradient boosting rejects the most different-people pairs.
- **Weakness.** The test set has very few hard negatives (different people with the same name key and
  shared context). The 150 hardest *unidentified* pairs are in `docs/labels/entity_pairs.csv` for manual
  labelling (`make eval-labels`), which is the planned next step for a credible precision estimate.

### Reasoning
On the real slice OWL 2 RL inference changes one of the twenty competency questions (collection
membership, through `hasPart`/`isPartOf` inverse and transitivity). Several competency questions return
no rows on the slice because they are anchored to fixture entities (e.g. "numpy", "Oceanography"); they
are answered on the fixture graph in the test suite. Identity (`owl:sameAs`) is deliberately not
materialised (docs/DECISIONS.md D-016): doing so made reasoning cost grow with cluster size.

### Hybrid search
BM25 is the strongest system on these queries (overall NDCG@10 0.746 vs 0.633 hybrid and 0.498 dense).
Known-item queries are easy for every system; subject queries are hard, and dense retrieval with MiniLM
is weakest there. Two causes: the evaluation's queries reuse indexed text (truncated titles, exact subject
labels), which favours lexical matching, and equal-weight RRF lets the weaker dense ranking pull good
lexical hits down. **Next steps:** paraphrased and human-judged queries, weighted fusion tuned on a
held-out query set, and a stronger embedding model.

### Property graph and analytics
Every Cypher query that has a SPARQL twin and finished returned identical results. Neo4j answered the
aggregation-heavy joins in under a second to a few seconds where embedded Oxigraph took minutes or hit
the 300 s limit — the workload the property-graph projection and the read replica exist for. The
collaboration network is fragmented (the slice is a set of separate communities): the largest connected
component holds only a few percent of people, and the most central people belong to the OpenAIRE
infrastructure group, which links many outputs.

### Subject enrichment
The TF-IDF + logistic-regression classifier is clearly the best of the three approaches on held-out
records (split by title group so versions never straddle train and test). With the local 7B model, the
LLM choosing from retrieved candidates is less precise and emits fewer subjects, and using the LLM as a
verifier of the classifier's proposals *lowers* precision: it rejects many correct proposals. Part of
that is by design — an LLM answer is kept only if its concept IRI is in the offered list and its evidence
span literally occurs in the record, and the model often paraphrases instead of copying. That rule is what
keeps unsupported subjects out of the curation queue. **Next steps:** a stronger model, fuzzy evidence
matching with a minimum overlap, and the 100 human labels in `docs/labels/enrichment.csv` to measure
precision of the suggestions actually proposed.

### Anomaly detection
On injected incidents, the robust z-score detects every field-drop and licence-rename incident in the
first affected week, but its point precision is low because the real weekly history is bursty (it also
flags many clean weeks). IsolationForest raises fewer false alarms but misses volume spikes entirely.
Volume enters both detectors as log(1 + volume). **Next steps:** per-feature thresholds (coverage features
are stable, volume is not), requiring agreement between detectors, and seasonal baselines.

### GraphRAG vs vector RAG
**Graph retrieval more than doubles answer quality.** Name recall rises from 0.28 (vector) to 0.66
(graph), and the judged-faithful rate from 0.64 to 0.86, with the same model and prompt. The gain is
largest where the answer is a relationship rather than text:

| Question type | Vector | Graph |
|---|---|---|
| Affiliations | 0.14 | 0.87 |
| Co-authors | 0.50 | 0.93 |
| Subjects of an organisation | 0.10 | 0.53 |

Vector retrieval never puts the gold entities into the context (gold in context 0.0). Record passages
mention organisations only as text, so a vector-RAG answer is right only when a retrieved passage happens
to name them. Graph context costs about 40 % more tokens and roughly doubles the median latency (13.5 s
against 7.5 s). The extra time is the model reading the longer context; retrieval itself takes about
0.5 s.

**Where GraphRAG does not help yet.**
- *Three-hop questions.* Organisations of the creators of outputs about a subject, and the reverse,
  need three hops. Retrieval stops at two, so the gold is almost never in context (0.03 and 0.0). The
  0.27–0.53 recall there comes from organisation and subject names that appear in record passages.
- *Hybrid.* Adding the top vector passages to the graph context helped on organisations-by-subject
  (0.37 against 0.27) and on the small free-form set. It hurt on title questions (0.53 against 0.70),
  probably because the extra passages are similar-titled records that compete with the right one (an
  untested explanation). Overall it is slightly below graph (0.62 against 0.66).
- *Citations.* The model cites the supporting record IRIs (outputs) rather than the organisation or
  person IRIs that the gold set uses, and often cites nothing. Nearly every citation points into the
  context (precision 0.99–1.0), but "citation precision (gold)" is 0 for all systems. The metric as defined
  does not credit citing the record that carries the fact.

These numbers come after three retrieval fixes found by measuring gold-in-context per question type
(docs/DECISIONS.md D-022):
1. Quoted titles now outrank generic labels when picking seeds.
2. ORCID/ROR-identified entities now outrank the unresolved duplicates that share their name.
3. The fan-out budget is now shared across edge types.

Before them, graph retrieval had the gold in context for 21 % of questions, and its name recall was
0.48. The fixes were developed on the same 50 questions they are scored on, so the 0.66 is optimistic; a fresh
question set would be the fair test. The "faithful" judge is the same 7B model that writes the answers. The free-form figures (15 questions) are uncalibrated LLM-judge verdicts until
docs/labels/graphrag_judge.csv is labelled.

**Next steps:**
- A fresh, held-out question set.
- Question-type-aware expansion (or `hops=3` with a tighter fan-out) for subject–organisation
  questions.
- Seeding through the entity-resolution clusters instead of labels.
- Scoring citations against the records that carry the gold facts.
- Calibrating the judge with the labelled file.

### QLever read replica
Latency has not been measured on the full slice. On the fixture graph, run in CI, 16 of the 25 example queries
return the same results as Oxigraph; docs/STORES.md has the details.

### Agent (NL → SPARQL)
With a local 7B model (`mistral:latest` through Ollama), context is what makes the agent usable: going
from no context to ontology + similar examples + resolved entities roughly triples execution accuracy and
raises query validity from a quarter to about two thirds, while halving how often the repair loop is
needed. Easy and medium questions benefit most; hard questions (transitive paths, provenance, nested
aggregates) stay mostly unsolved. Routing is reliable: every impact and curation request reached the right
tool, and nine of ten out-of-scope prompts were refused (a sports trivia question starting with "Who…"
was treated as a graph question). Latency is model latency on a laptop: tens of seconds per question.

The evaluation compares result *sets*: the union default graph repeats a fact once per source graph, so
duplicate rows are not counted as a different answer — but a wrong COUNT is (docs/DECISIONS.md D-018, which
also keeps the first run's numbers). The dominant remaining errors are valid queries with wrong semantics
(missing DISTINCT in counts, reversed property direction) and malformed aggregates.

**Next steps:** a stronger model behind the same benchmark; property-direction hints in the ontology
context; few-shot examples that cover aggregates and property paths; a "count" verifier step.

## Limitations and next steps

- Entity-resolution precision needs human-labelled hard negatives (label file provided).
- Competency questions should get slice-anchored twins so inference effects are visible on real data.
- The QLever replica agrees with Oxigraph on only 16 of 25 queries on the fixture graph.
- CI starts every Docker profile on the small fixture slice. The full slice has only been run without Docker,
  and the Airflow DAGs have not been run end to end on a schedule.
