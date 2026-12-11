# Mappings

Generated from the YAML crosswalks in `mappings/` by `kg map docs`. Do not edit by hand.

## cff (`mappings/cff.yaml`)

CITATION.cff is YAML. Authors are given/family structured; doi or identifiers[].value carry the DOI; license is an SPDX identifier string.

- Document kind: **yaml**
- Output IRI: DOI from `doi`, fallback key from `repository-code`
- Type: `type` mapped via {'software': 'Software', 'dataset': 'Dataset'} (default **Software**)

| Target property | Source path | Transforms |
|---|---|---|
| rmkg:title | `title` | strip |
| rmkg:description | `abstract` | strip |
| rmkg:version | `version` | strip |
| rmkg:license | `license` | spdx |
| rmkg:dateIssued | `date-released` | datatype:date |

- Creators from `authors.*` (ORCID/affiliation where present)
- Subjects from `keywords.*`

## codemeta (`mappings/codemeta.yaml`)

CodeMeta describes software repositories in schema.org terms plus software specifics. softwareRequirements become rmkg:dependsOn edges so dependency chains reach the impact analysis.

- Document kind: **json**
- Output IRI: DOI from `identifier`, fallback key from `codeRepository`
- Type: `@type` mapped via {'SoftwareSourceCode': 'Software', 'SoftwareApplication': 'Software'} (default **Software**)

| Target property | Source path | Transforms |
|---|---|---|
| rmkg:title | `name` | strip |
| rmkg:description | `description` | strip |
| rmkg:version | `version` | strip |
| rmkg:license | `license` | spdx |
| rmkg:dateIssued | `datePublished` | datatype:date |

- Creators from `author.*` (ORCID/affiliation where present)
- Subjects from `keywords.*`
- Relations from `softwareRequirements.*`: dependsOn

## datacite_json (`mappings/datacite_json.yaml`)

DataCite is the richest source: creators carry ORCID name identifiers and ROR-identified affiliations, subjects are explicit, relatedIdentifiers map to typed relations, and rightsList usually names an SPDX identifier.

- Document kind: **json**
- Output IRI: DOI from `attributes.doi`
- Type: `attributes.types.resourceTypeGeneral` mapped via {'Dataset': 'Dataset', 'Software': 'Software', 'Text': 'Publication', 'JournalArticle': 'Publication', 'Preprint': 'Publication', 'Report': 'Publication', 'Dissertation': 'Publication'} (default **OtherOutput**)

| Target property | Source path | Transforms |
|---|---|---|
| rmkg:title | `attributes.titles.*.title` | html, lang from source |
| rmkg:description | `attributes.descriptions.*.description` | html |
| rmkg:publicationYear | `attributes.publicationYear` | datatype:date |
| rmkg:version | `attributes.version` | strip |
| rmkg:license | `attributes.rightsList.*.rightsIdentifier` | spdx |
| rmkg:license | `attributes.rightsList.*.rightsUri` | spdx |

- Creators from `attributes.creators.*` (ORCID/affiliation where present)
- Subjects from `attributes.subjects.*.subject`
- Relations from `attributes.relatedIdentifiers.*`: IsSupplementTo→rmkg:supplementTo, IsDerivedFrom→rmkg:derivedFrom, IsNewVersionOf→rmkg:newVersionOf, IsVersionOf→rmkg:isVersionOf, IsPartOf→rmkg:isPartOf, HasPart→rmkg:hasPart, References→rmkg:references, Cites→rmkg:references, Requires→rmkg:dependsOn

## oai_datacite (`mappings/datacite_xml.yaml`)

DataCite kernel-4 XML wrapped in oai_datacite. Same information model as the DataCite JSON, so the crosswalk mirrors datacite_json.yaml in XPath. Known export quirk: Zenodo writes the creator's ORCID into <affiliation>; the mapper rejects identifier-shaped affiliation names.

- Document kind: **xml**
- Output IRI: DOI from `.//dcx:identifier[@identifierType="DOI"]/text()`, fallback key from `./oai:header/oai:identifier/text()`
- Type: `.//dcx:resourceType/@resourceTypeGeneral` mapped via {'Dataset': 'Dataset', 'Software': 'Software', 'Text': 'Publication', 'JournalArticle': 'Publication', 'Preprint': 'Publication', 'Report': 'Publication', 'Dissertation': 'Publication', 'ConferencePaper': 'Publication', 'Book': 'Publication', 'BookChapter': 'Publication'} (default **OtherOutput**)

| Target property | Source path | Transforms |
|---|---|---|
| rmkg:title | `.//dcx:titles/dcx:title[not(@titleType)]/text()` | html, lang from source |
| rmkg:description | `.//dcx:descriptions/dcx:description[@descriptionType="Abstract"]/text()` | html, lang from source |
| rmkg:publicationYear | `.//dcx:publicationYear/text()` | datatype:date |
| rmkg:dateIssued | `.//dcx:dates/dcx:date[@dateType="Issued"]/text()` | datatype:date |
| rmkg:version | `.//dcx:version/text()` | strip |
| rmkg:license | `.//dcx:rightsList/dcx:rights/@rightsURI` | spdx |
| rmkg:license | `.//dcx:rightsList/dcx:rights/@rightsIdentifier` | spdx |

- Creators from `.//dcx:creators/dcx:creator` (ORCID/affiliation where present)
- Subjects from `.//dcx:subjects/dcx:subject/text()`
- Relations from `.//dcx:relatedIdentifiers/dcx:relatedIdentifier`: IsSupplementTo→rmkg:supplementTo, IsDerivedFrom→rmkg:derivedFrom, IsNewVersionOf→rmkg:newVersionOf, IsVersionOf→rmkg:isVersionOf, IsPartOf→rmkg:isPartOf, HasPart→rmkg:hasPart, References→rmkg:references, Cites→rmkg:references, Requires→rmkg:dependsOn

## oai_dc (`mappings/oai_dc.yaml`)

Simple Dublin Core as served by Zenodo's OAI-PMH endpoint. DC is flat and weakly typed: creators are plain names (split heuristically), identifiers are scanned for DOIs, dc:rights URLs are mapped to SPDX where recognised.

- Document kind: **xml**
- Output IRI: DOI from `.//dc:identifier/text()`, fallback key from `./oai:header/oai:identifier/text()`
- Type: `.//dc:type/text()` mapped via {'Dataset': 'Dataset', 'Software': 'Software', 'Text': 'Publication', 'info:eu-repo/semantics/article': 'Publication', 'info:eu-repo/semantics/preprint': 'Publication', 'info:eu-repo/semantics/report': 'Publication', 'info:eu-repo/semantics/book': 'Publication', 'info:eu-repo/semantics/bookPart': 'Publication', 'info:eu-repo/semantics/conferencePaper': 'Publication', 'info:eu-repo/semantics/conferenceProceedings': 'Publication', 'info:eu-repo/semantics/doctoralThesis': 'Publication', 'info:eu-repo/semantics/masterThesis': 'Publication', 'info:eu-repo/semantics/review': 'Publication', 'info:eu-repo/semantics/technicalDocumentation': 'Publication', 'info:eu-repo/semantics/workingPaper': 'Publication'} (default **OtherOutput**)

| Target property | Source path | Transforms |
|---|---|---|
| rmkg:title | `.//dc:title/text()` | html, lang from source |
| rmkg:description | `.//dc:description/text()` | html, lang from source |
| rmkg:dateIssued | `.//dc:date/text()` | datatype:date |
| rmkg:license | `.//dc:rights/text()` | spdx |

- Creators from `.//dc:creator` (ORCID/affiliation where present)
- Subjects from `.//dc:subject/text()`

## schema_jsonld (`mappings/schema_jsonld.yaml`)

schema.org JSON-LD embedded in landing pages. Types arrive as schema.org class names; creators are Person objects whose @id is often an ORCID URL.

- Document kind: **json**
- Output IRI: DOI from `@id`, fallback key from `url`
- Type: `@type` mapped via {'Dataset': 'Dataset', 'SoftwareSourceCode': 'Software', 'SoftwareApplication': 'Software', 'ScholarlyArticle': 'Publication', 'Article': 'Publication', 'CreativeWork': 'OtherOutput'} (default **OtherOutput**)

| Target property | Source path | Transforms |
|---|---|---|
| rmkg:title | `name` | strip |
| rmkg:description | `description` | html |
| rmkg:dateIssued | `datePublished` | datatype:date |
| rmkg:license | `license` | spdx |
| rmkg:version | `version` | strip |

- Creators from `creator.*` (ORCID/affiliation where present)
- Subjects from `keywords`
