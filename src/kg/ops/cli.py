"""`kg pipeline` — every stage in order, each idempotent."""

from __future__ import annotations

import json
import time
from typing import Any

import typer

from kg.logging import current_run_id, get_logger, new_run_id

cli_app = typer.Typer(no_args_is_help=True, help="Run the whole pipeline.")
log = get_logger(__name__)

STAGES = ["harvest", "map", "link", "validate", "load", "vocab", "reason"]


def run_stages(stages: list[str], slice_name: str = "default") -> dict[str, Any]:
    import asyncio
    from pathlib import Path

    from kg.harvest.cli import _run_all
    from kg.link.run import run_link
    from kg.load.run import run_load, write_run_diff
    from kg.map.cli import map_one, remove_mapped
    from kg.map.engine import load_crosswalks
    from kg.map.vocab import load_vocabulary_and_links
    from kg.ops import db
    from kg.reason.owl_rl import materialise
    from kg.validate.shacl import run_validation

    results: dict[str, Any] = {"run_id": current_run_id()}
    for stage in stages:
        started = time.perf_counter()
        if stage == "harvest":
            asyncio.run(_run_all(slice_name, None))
            results[stage] = "done"
        elif stage == "map":
            crosswalks = load_crosswalks()
            db.init_db()
            with db.session_scope() as session:
                rows = session.query(db.RecordState).filter(db.RecordState.status == "active").all()
                gone = session.query(db.RecordState).filter(db.RecordState.status == "deleted").all()
            removed = sum(remove_mapped(r.source, r.record_id) for r in gone)
            mapped = failed = 0
            for row in rows:
                if row.raw_path and Path(row.raw_path).exists():
                    try:
                        out = map_one(row.source, row.record_id, Path(row.raw_path), crosswalks)
                        mapped += out is not None
                    except Exception as exc:
                        failed += 1
                        log.warning("map failed", record_id=row.record_id, error=str(exc))
            results[stage] = {"mapped": mapped, "failed": failed, "removed": removed}
        elif stage == "link":
            results[stage] = run_link()
        elif stage == "validate":
            results[stage] = run_validation()
        elif stage == "load":
            results[stage] = run_load()
            write_run_diff(current_run_id())
        elif stage == "vocab":
            results[stage] = load_vocabulary_and_links()
        elif stage == "reason":
            results[stage] = materialise()
        else:
            raise typer.BadParameter(f"unknown stage {stage}")
        log.info("stage done", stage=stage, seconds=round(time.perf_counter() - started, 2))
    return results


@cli_app.command("run")
def run(
    slice: str = typer.Option("default", "--slice"),
    skip_harvest: bool = typer.Option(False, help="Start from already-harvested raw records"),
    stages: str = typer.Option("", help="Comma-separated subset of: " + ",".join(STAGES)),
) -> None:
    """harvest → map → link → validate → load → vocab → reason."""
    new_run_id()
    selected = [s.strip() for s in stages.split(",") if s.strip()] or [
        s for s in STAGES if not (skip_harvest and s == "harvest")
    ]
    typer.echo(json.dumps(run_stages(selected, slice), indent=2, default=str))


def ingest_fixtures() -> dict[str, int]:
    """Register the recorded real fixtures as harvested records (offline tiny slice)."""
    import json as _json

    from lxml import etree

    from kg.harvest.base import _apply_record
    from kg.harvest.models import HarvestStats, RawRecord
    from kg.ops import db
    from kg.settings import PROJECT_ROOT, data_dir

    real = PROJECT_ROOT / "tests" / "fixtures" / "real"
    oai = "{http://www.openarchives.org/OAI/2.0/}"
    records: list[RawRecord] = []
    for fname, prefix in (
        ("zenodo_rse_oai_dc.xml", "oai_dc"),
        ("zenodo_rse_oai_datacite.xml", "oai_datacite"),
    ):
        root = etree.parse(str(real / fname)).getroot()
        for rec in root.iter(oai + "record"):
            ident = rec.findtext(f"{oai}header/{oai}identifier") or ""
            records.append(
                RawRecord(
                    source=f"zenodo_oai:user-rse:{prefix}",
                    record_id=ident,
                    format=prefix,
                    content=etree.tostring(rec, encoding="unicode"),
                )
            )
    for fname in ("datacite_rse.json", "datacite_software.json"):
        for item in _json.loads((real / fname).read_text(encoding="utf-8"))["data"]:
            records.append(
                RawRecord(
                    source="datacite",
                    record_id=f"doi:{item['id'].lower()}",
                    format="datacite_json",
                    content=_json.dumps(item, sort_keys=True, ensure_ascii=False),
                )
            )
    for url, blocks in _json.loads((real / "landing_jsonld_rse.json").read_text(encoding="utf-8")).items():
        records.append(
            RawRecord(
                source="landing_jsonld",
                record_id=url,
                format="schema_jsonld",
                content=_json.dumps(blocks, sort_keys=True, ensure_ascii=False),
            )
        )
    for key, text in _json.loads((real / "codemeta_cff.json").read_text(encoding="utf-8")).items():
        records.append(
            RawRecord(
                source="codemeta",
                record_id=key,
                format="codemeta" if key.endswith(".json") else "cff",
                content=text,
            )
        )
    db.init_db()
    counts: dict[str, int] = {}
    for record in records:
        stats = HarvestStats(source=record.source, started_at=db.utcnow())
        _apply_record(record, data_dir("raw", record.source, "records"), stats, current_run_id())
        counts[record.source] = counts.get(record.source, 0) + 1
    return counts


@cli_app.command("fixtures")
def fixtures() -> None:
    """Offline tiny slice: recorded real fixtures → map → link → validate → load → reason."""
    new_run_id()
    ingested = ingest_fixtures()
    results = run_stages(["map", "link", "validate", "load", "reason"])
    typer.echo(json.dumps({"ingested": ingested, **results}, indent=2, default=str))
