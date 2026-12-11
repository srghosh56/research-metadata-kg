# Ontology

`ontology/rmkg.ttl` — OWL 2, namespace `https://w3id.org/rmkg/ontology#` (prefix `rmkg:`),
instances under `https://w3id.org/rmkg/id/`. A JSON-LD context for the model is published at
`ontology/context.jsonld`. The w3id.org namespace is not registered yet, so these IRIs identify things but do
not resolve in a browser.

## Model

```mermaid
classDiagram
    class ResearchOutput {
      doi : string [functional]
      title : langString
      description : langString
      publicationYear : gYear
      dateIssued : date
      version : string
    }
    class Dataset
    class Software
    class Publication
    class OtherOutput
    class Person {
      orcid : string [functional]
      name  givenName  familyName
    }
    class Organization {
      ror : string [functional]
      name
    }
    class Subject {
      skos_prefLabel
    }

    ResearchOutput <|-- Dataset
    ResearchOutput <|-- Software
    ResearchOutput <|-- Publication
    ResearchOutput <|-- OtherOutput

    ResearchOutput --> Person : creator
    ResearchOutput --> Organization : creator / publisher
    Person --> Organization : affiliation
    ResearchOutput --> Subject : about
    ResearchOutput --> ResearchOutput : dependsOn (transitive)
    ResearchOutput --> ResearchOutput : isPartOf (transitive) / hasPart (inverse)
    ResearchOutput --> ResearchOutput : derivedFrom / supplementTo / newVersionOf / references
```

## Reuse vs mint

| Decision | Rationale |
|---|---|
| **Reuse** `schema:Person`/`schema:Organization` (equivalentClass) | Their meaning matches exactly; equivalence keeps the graph consumable by schema.org tooling without forcing us to use schema.org IRIs internally. |
| **Reuse** `dcat:Dataset` (equivalentClass to `rmkg:Dataset`) | DCAT is the catalogue standard; `/catalog` serves DCAT directly off the graph. |
| **Reuse** PROV-O for lineage (`prov:Entity`, `prov:Activity`, `prov:wasGeneratedBy`, `prov:wasDerivedFrom`) | Provenance is PROV-O's exact job; record graphs and pipeline runs are typed with it. |
| **Reuse** SKOS for subjects | The UNESCO Thesaurus and source keywords both fit `skos:Concept` + `prefLabel`/`broader`. |
| **Mint** `rmkg:ResearchOutput` and the typed subclasses | No reused vocabulary gives one superclass covering dataset+software+publication with disjointness from agents and the axioms below. |
| **Mint** `rmkg:dependsOn`, `rmkg:derivedFrom`, `rmkg:supplementTo`, `rmkg:newVersionOf`, `rmkg:references` | DataCite relation types are plain strings in the source; impact analysis needs them as first-class properties with chosen semantics (see axioms). `rdfs:seeAlso`/`subPropertyOf` links tie them back to schema.org and PROV where justified. |
| **Mint** `rmkg:doi` / `rmkg:orcid` / `rmkg:ror` as functional datatype properties | Identifier *values* in normalised bare form drive entity resolution and SHACL pattern checks; functionality lets OWL RL flag two different DOIs on one node as an inconsistency. |

## Axioms that earn their keep

- `rmkg:hasPart owl:inverseOf rmkg:isPartOf` — sources state either direction; queries can use one.
- `rmkg:isPartOf`, `rmkg:dependsOn` are `owl:TransitiveProperty` — part-of rollups and dependency
  chains are the backbone of impact analysis; materialised by OWL 2 RL reasoning.
- `owl:FunctionalProperty` on `doi`/`orcid`/`ror` — two values on one node signal a merge error.
- Disjointness (`ResearchOutput` ⊥ `Person` ⊥ `Organization`) — catches mapping bugs where an agent
  IRI lands in a creator position of the wrong kind.
- Property chain `creatorOf ∘ isPartOf ⊑ contributedTo` — creators of parts are surfaced as
  contributors to collections without duplicating triples at load time.
- `rmkg:newVersionOf` is deliberately **not** transitive: version *hops* carry meaning for impact
  ranking; chains are walked with SPARQL property paths instead.

## Open world vs closed world

OWL assumes an open world: "no licence triple" never *implies* "unlicensed", so the ontology cannot
enforce "every output must have a licence" — stating it as an axiom would just trigger inference of
an unknown licence individual, not an error. Completeness rules are closed-world checks and live in
SHACL: `sh:minCount 1` on `rmkg:license` *reports* the missing triple. Rule of thumb used
throughout: **OWL to infer what must be true, SHACL to reject what must not be stored.**

## Versioning and safe change

- `owl:versionInfo` + `owl:versionIRI` on the ontology header; semantic versioning
  (major = breaking: removed/renarrowed terms; minor = added terms; patch = documentation).
- Changes land as: edit `rmkg.ttl` → ontology hygiene tests (labels, definitions, axioms) →
  competency-question suite (all 20 must still answer) → SHACL fixtures revalidated → version bump.
- Deprecation instead of deletion: a replaced term gets `owl:deprecated true` and a
  `dct:isReplacedBy` pointer for one minor version before removal.

## Competency questions

The 20 questions the ontology must answer live in `queries/cq/*.rq`, one SPARQL file each, with the
question stated in the leading comment. `tests/unit/test_competency_questions.py` runs each against
the fixture graph and fails if any returns no rows.
