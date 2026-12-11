"""`kg map` commands: run the crosswalk mapper, generate mapping docs."""

from __future__ import annotations

import functools
import hashlib
from pathlib import Path

import typer

from kg.logging import get_logger, new_run_id
from kg.map.engine import MAPPINGS_DIR, Crosswalk, load_crosswalks, map_record
from kg.ops import db
from kg.settings import PROJECT_ROOT, data_dir

cli_app = typer.Typer(no_args_is_help=True, help="Map raw records to ontology triples via crosswalks.")
log = get_logger(__name__)


def _oai_record_format(source: str) -> str | None:
    """zenodo_oai:<set>:<prefix> -> <prefix>."""
    if source.startswith("zenodo_oai") or ":oai_" in source:
        return source.rsplit(":", 1)[-1]
    return None


def map_one(source: str, record_id: str, raw_path: Path, crosswalks: dict[str, Crosswalk]) -> Path | None:
    """Map a single raw record file; returns the mapped TTL path (idempotent)."""
    fmt = _oai_record_format(source)
    if fmt is None:
        if source == "datacite" or source.startswith("test_dc"):
            fmt = "datacite_json"
        elif source == "landing_jsonld":
            fmt = "schema_jsonld"
        elif source == "codemeta":
            fmt = "codemeta" if raw_path.suffix == ".json" or record_id.endswith(".json") else "cff"
        else:
            fmt = source
    if record_id.endswith("CITATION.cff"):
        fmt = "cff"
    crosswalk = crosswalks.get(fmt)
    if crosswalk is None:
        log.warning("no crosswalk for format", source=source, format=fmt)
        return None

    # One mapped file per record (stable name), rewritten only when the raw
    # content hash changes, so a changed record never leaves a stale copy.
    out_path = mapped_path(source, record_id)
    raw_hash = raw_path.stem
    version = mapper_version(crosswalk.format)
    if out_path.exists():
        with out_path.open(encoding="utf-8") as fh:
            if fh.readline().rstrip().endswith(f" raw={raw_hash} mapper={version}"):
                return out_path

    content = raw_path.read_text(encoding="utf-8")
    mapped = map_record(crosswalk, content, source, record_id)
    if mapped is None or len(mapped.graph) == 0:
        return None
    header = (
        f"# source={source} record={record_id} entity={mapped.output_iri} raw={raw_hash} mapper={version}\n"
    )
    out_path.write_text(header + mapped.graph.serialize(format="turtle"), encoding="utf-8")
    return out_path


@functools.lru_cache(maxsize=32)
def mapper_version(fmt: str) -> str:
    """Hash of the mapping code and this format's crosswalk: editing either
    re-maps the affected records on the next run, unchanged ones are skipped."""
    from kg.map import engine

    digest = hashlib.sha256(Path(engine.__file__).read_bytes())
    for path in sorted(MAPPINGS_DIR.glob("*.yaml")):
        if Crosswalk.load(path).format == fmt:
            digest.update(path.read_bytes())
    digest.update(Path(__file__).parents[1].joinpath("ontology", "ns.py").read_bytes())
    return digest.hexdigest()[:12]


def mapped_path(source: str, record_id: str) -> Path:
    key = hashlib.sha256(record_id.encode()).hexdigest()[:32]
    return data_dir("mapped", source.replace(":", "__")) / f"{key}.ttl"


def remove_mapped(source: str, record_id: str) -> bool:
    path = mapped_path(source, record_id)
    if path.exists():
        path.unlink()
        return True
    return False


@cli_app.command("run")
def run() -> None:
    """Map every active harvested record whose mapping is not on disk yet."""
    run_id = new_run_id()
    crosswalks = load_crosswalks()
    db.init_db()
    mapped_count = skipped = failed = 0
    with db.session_scope() as session:
        rows = session.query(db.RecordState).filter(db.RecordState.status == "active").all()
        gone = session.query(db.RecordState).filter(db.RecordState.status == "deleted").all()
    for row in gone:
        remove_mapped(row.source, row.record_id)
    started = db.utcnow()
    for row in rows:
        if not row.raw_path or not Path(row.raw_path).exists():
            continue
        try:
            out = map_one(row.source, row.record_id, Path(row.raw_path), crosswalks)
        except Exception as exc:
            failed += 1
            log.warning("mapping failed", source=row.source, record_id=row.record_id, error=str(exc))
            continue
        if out is None:
            skipped += 1
        else:
            mapped_count += 1
    with db.session_scope() as session:
        session.add(
            db.RunStat(
                run_id=run_id,
                source="all",
                stage="map",
                started_at=started,
                finished_at=db.utcnow(),
                counts={"mapped": mapped_count, "skipped": skipped, "failed": failed},
            )
        )
    log.info("map done", mapped=mapped_count, skipped=skipped, failed=failed)


@cli_app.command("docs")
def docs() -> None:
    """Generate docs/MAPPING.md from the YAML crosswalks."""
    lines = [
        "# Mappings",
        "",
        "Generated from the YAML crosswalks in `mappings/` by `kg map docs`. Do not edit by hand.",
        "",
    ]
    for path in sorted(MAPPINGS_DIR.glob("*.yaml")):
        cw = Crosswalk.load(path)
        lines += [f"## {cw.format} (`mappings/{path.name}`)", ""]
        if cw.doc:
            lines += [cw.doc.strip(), ""]
        lines += [
            f"- Document kind: **{cw.kind}**",
            f"- Output IRI: DOI from `{cw.iri_doi_path}`"
            + (f", fallback key from `{cw.iri_fallback_path}`" if cw.iri_fallback_path else ""),
            f"- Type: `{cw.type_path}` mapped via {cw.type_map or '{}'} (default **{cw.type_default}**)",
            "",
            "| Target property | Source path | Transforms |",
            "|---|---|---|",
        ]
        for spec in cw.fields:
            extras = list(spec.transforms)
            if spec.datatype:
                extras.append(f"datatype:{spec.datatype}")
            if spec.lang_path:
                extras.append("lang from source")
            lines.append(f"| rmkg:{spec.target} | `{spec.path}` | {', '.join(extras) or '—'} |")
        if cw.agents.get("creators"):
            lines += [
                "",
                f"- Creators from `{cw.agents['creators']['path']}` (ORCID/affiliation where present)",
            ]
        if cw.subjects_path:
            lines += [f"- Subjects from `{cw.subjects_path}`"]
        if cw.relations:
            rel_desc = cw.relations.get("fixed") or ", ".join(
                f"{k}→rmkg:{v}" for k, v in cw.relations.get("map", {}).items()
            )
            lines += [f"- Relations from `{cw.relations['path']}`: {rel_desc}"]
        lines.append("")
    out = PROJECT_ROOT / "docs" / "MAPPING.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    typer.echo(f"wrote {out}")


__all__ = ["cli_app", "map_one"]


@cli_app.command("vocab")
def vocab() -> None:
    """Download (cached) and load the SKOS vocabulary graph; link keywords to it."""
    import json

    from kg.map.vocab import load_vocabulary_and_links

    new_run_id()
    typer.echo(json.dumps(load_vocabulary_and_links()))
