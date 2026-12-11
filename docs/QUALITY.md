# Quality: inference (OWL) vs validation (SHACL)

Two different questions get confused constantly:

- **OWL asks:** *given what is stated, what else must be true?* (open world — absent facts are
  unknown, never false)
- **SHACL asks:** *does the stored data meet our closed-world rules right now?*

## One real example from this data

Zenodo's Dublin Core record for the dataset `10.5281/zenodo.1001` arrives without a recognisable
licence IRI (its `dc:rights` was free text the SPDX mapper could not identify).

- The ontology says nothing is wrong: under OWL's open-world assumption the dataset may well have
  a licence nobody has stated yet. Writing "every ResearchOutput has a licence" as an OWL axiom
  would not flag the record — a reasoner would simply infer the *existence* of an anonymous
  licence individual.
- The SHACL shape `rmkg:ResearchOutputShape` instead *checks the data as stored*:
  `sh:path rmkg:license ; sh:minCount 1 ; sh:severity sh:Warning` produces a warning that lowers
  the record's quality score and shows up in the per-run validation report, without quarantining
  an otherwise useful record.

Meanwhile OWL earns its keep elsewhere on the same record: `hasPart owl:inverseOf isPartOf` lets
the collection membership stated one way be queried both ways after reasoning (part 7).

## Severity policy

| Check | Severity | Effect |
|---|---|---|
| no title, no creator, malformed DOI/ORCID/ROR, wrong datatypes, foreign IRI scheme | Violation | record quarantined to `data/quarantine/<source>/` with a reasons file; issues stored per run |
| missing licence / description / subject, nameless person or organisation | Warning | loaded, but quality score drops and the warning is recorded |

## Quality score

Per record: `0.4·completeness + 0.3·identifiers + 0.2·licence + 0.1·links`, where completeness
covers title/description/subject/date, identifiers cover the DOI plus the share of creators with
ORCIDs, and links is any typed relation to another output. Scores are stored per run in the
operational store, so per-source quality is a time series (used by anomaly detection in part 16).
