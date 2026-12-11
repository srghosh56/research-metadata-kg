"""SHACL validation and per-record quality scoring."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pyshacl import validate as shacl_validate
from rdflib import Graph, URIRef
from rdflib.namespace import RDF, SH

from kg.logging import current_run_id, get_logger
from kg.ontology.ns import RMKG
from kg.ops import db
from kg.settings import PROJECT_ROOT, data_dir

log = get_logger(__name__)

SHAPES_PATH = PROJECT_ROOT / "shapes" / "rmkg.shapes.ttl"


@dataclass
class ValidationResult:
    record_path: Path
    conforms: bool
    violations: list[dict[str, str]] = field(default_factory=list)
    warnings: list[dict[str, str]] = field(default_factory=list)

    @property
    def quarantined(self) -> bool:
        return bool(self.violations)


def _shapes_graph() -> Graph:
    g = Graph()
    g.parse(SHAPES_PATH, format="turtle")
    return g


def validate_graph(data: Graph, shapes: Graph | None = None) -> tuple[bool, list[dict[str, str]]]:
    """Run pySHACL; returns (conforms_without_violations, issues)."""
    shapes = shapes if shapes is not None else _shapes_graph()
    _conforms, report_graph, _text = shacl_validate(
        data, shacl_graph=shapes, inference="none", abort_on_first=False
    )
    issues: list[dict[str, str]] = []
    for result in report_graph.subjects(RDF.type, SH.ValidationResult):
        severity = report_graph.value(result, SH.resultSeverity)
        message = report_graph.value(result, SH.resultMessage)
        focus = report_graph.value(result, SH.focusNode)
        shape = report_graph.value(result, SH.sourceShape)
        issues.append(
            {
                "severity": "violation" if severity == SH.Violation else "warning",
                "message": str(message or ""),
                "focus": str(focus or ""),
                "shape": str(shape or ""),
            }
        )
    has_violation = any(i["severity"] == "violation" for i in issues)
    return not has_violation, issues


# ------------------------------------------------------------------ quality

RECOMMENDED_FIELDS = [RMKG.title, RMKG.description, RMKG.about, RMKG.publicationYear, RMKG.dateIssued]
LINK_FIELDS = [
    RMKG.dependsOn,
    RMKG.derivedFrom,
    RMKG.supplementTo,
    RMKG.newVersionOf,
    RMKG.references,
    RMKG.isPartOf,
    RMKG.hasPart,
]


def quality_score(g: Graph, output_iri: URIRef) -> dict[str, Any]:
    """0..1 score: completeness, identifiers, licence, link coverage."""
    present = sum(1 for p in RECOMMENDED_FIELDS if g.value(output_iri, p) is not None)
    # year OR date counts once, not twice
    if g.value(output_iri, RMKG.publicationYear) is not None and g.value(output_iri, RMKG.dateIssued):
        present -= 1
    completeness = present / 4  # title, description, subject, one date

    creators = list(g.objects(output_iri, RMKG.creator))
    creators_with_orcid = sum(1 for c in creators if g.value(c, RMKG.orcid) is not None)
    identifier = 0.0
    if g.value(output_iri, RMKG.doi) is not None:
        identifier += 0.5
    if creators:
        identifier += 0.5 * (creators_with_orcid / len(creators))

    licence = 1.0 if g.value(output_iri, RMKG.license) is not None else 0.0
    links = 1.0 if any(g.value(output_iri, p) is not None for p in LINK_FIELDS) else 0.0

    score = round(0.4 * completeness + 0.3 * identifier + 0.2 * licence + 0.1 * links, 4)
    return {
        "score": score,
        "completeness": round(completeness, 4),
        "identifier": round(identifier, 4),
        "licence": licence,
        "links": links,
    }


# ------------------------------------------------------------------ runner


def run_validation(mapped_dir: Path | None = None) -> dict[str, Any]:
    """Validate every mapped record; quarantine violations; store quality."""
    run_id = current_run_id()
    mapped_dir = mapped_dir or data_dir("mapped")
    quarantine_dir = data_dir("quarantine")
    # Every run re-validates everything, so the quarantine is rebuilt from
    # scratch: a record fixed upstream leaves quarantine on the next run.
    import shutil

    shutil.rmtree(quarantine_dir, ignore_errors=True)
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    shapes = _shapes_graph()
    db.init_db()

    totals = {"checked": 0, "quarantined": 0, "warnings": 0}
    per_source: dict[str, dict[str, float]] = {}
    started = db.utcnow()

    with db.session_scope() as session:
        for ttl_path in sorted(mapped_dir.glob("**/*.ttl")):
            source = ttl_path.parent.name
            g = Graph()
            g.parse(ttl_path, format="turtle")
            header = ttl_path.read_text(encoding="utf-8").splitlines()[0]
            record_id = (
                header.split("record=")[-1].split(" entity=")[0] if "record=" in header else ttl_path.stem
            )

            ok, issues = validate_graph(g, shapes)
            totals["checked"] += 1
            for issue in issues:
                session.add(
                    db.ValidationIssue(
                        run_id=run_id,
                        source=source,
                        record_id=record_id,
                        severity=issue["severity"],
                        message=issue["message"],
                        shape=issue["shape"],
                    )
                )
            totals["warnings"] += sum(1 for i in issues if i["severity"] == "warning")

            if not ok:
                totals["quarantined"] += 1
                target = quarantine_dir / source
                target.mkdir(parents=True, exist_ok=True)
                reason_path = target / (ttl_path.stem + ".reasons.json")
                reason_path.write_text(json.dumps(issues, indent=2), encoding="utf-8")
                (target / ttl_path.name).write_text(ttl_path.read_text(encoding="utf-8"), encoding="utf-8")
                continue

            # quality for each output node in the record graph
            for output in set(g.subjects(RMKG.doi, None)) | {
                s
                for t in (RMKG.Dataset, RMKG.Software, RMKG.Publication, RMKG.OtherOutput)
                for s in g.subjects(RDF.type, t)
            }:
                detail = quality_score(g, output)  # type: ignore[arg-type]
                session.add(
                    db.QualityScore(
                        run_id=run_id,
                        source=source,
                        record_id=record_id,
                        score=detail["score"],
                        detail=detail,
                    )
                )
                stats = per_source.setdefault(source, {"n": 0.0, "sum": 0.0})
                stats["n"] += 1
                stats["sum"] += detail["score"]

        session.add(
            db.RunStat(
                run_id=run_id,
                source="all",
                stage="validate",
                started_at=started,
                finished_at=db.utcnow(),
                counts={
                    **totals,
                    "avg_quality_per_source": {
                        s: round(v["sum"] / v["n"], 4) for s, v in per_source.items() if v["n"]
                    },
                },
            )
        )

    report = {**totals, "sources": {s: round(v["sum"] / max(v["n"], 1), 4) for s, v in per_source.items()}}
    report_path = data_dir("runs") / f"{run_id}_validation.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    log.info("validate done", report=report)
    return report
