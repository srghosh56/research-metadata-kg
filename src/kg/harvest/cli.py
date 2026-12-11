"""`kg harvest` commands."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer

from kg.harvest.base import Harvester, run_harvester
from kg.harvest.datacite import DataCiteHarvester
from kg.harvest.oai import OaiHarvester
from kg.harvest.web import GITHUB_REPO_RE, CodeRepoHarvester, LandingPageHarvester
from kg.logging import get_logger, new_run_id
from kg.ops import db
from kg.settings import load_config

cli_app = typer.Typer(no_args_is_help=True, help="Incremental harvesting of all configured sources.")
log = get_logger(__name__)


def _oai_harvesters() -> list[Harvester]:
    cfg = load_config()
    src = cfg.sources.get("zenodo_oai", {})
    harvesters: list[Harvester] = []
    prefixes = src.get("metadata_prefixes", ["oai_dc"])
    for entry in src.get("sets", [None]):
        set_spec = entry.get("spec") if isinstance(entry, dict) else entry
        cap = entry.get("max_records") if isinstance(entry, dict) else None
        for prefix in prefixes:
            name = f"zenodo_oai:{set_spec or 'all'}:{prefix}"
            harvester = OaiHarvester(
                source=name,
                base_url=src.get("base_url", "https://zenodo.org/oai2d"),
                metadata_prefix=prefix,
                set_spec=set_spec,
                rate_limit_per_second=float(src.get("rate_limit_per_second", 0.4)),
            )
            harvester.max_records = cap  # type: ignore[attr-defined]
            harvesters.append(harvester)
    return harvesters


def _oai_dois() -> tuple[list[str], set[str]]:
    """DOIs found by the OAI-PMH harvest, and those DataCite already has."""
    from kg.ontology.ns import normalise_doi

    db.init_db()
    dois: set[str] = set()
    with db.session_scope() as session:
        rows = (
            session.query(db.RecordState)
            .filter(
                db.RecordState.source.like("zenodo_oai:%:oai_datacite"), db.RecordState.status == "active"
            )
            .all()
        )
        known = {
            r.record_id.removeprefix("doi:")
            for r in session.query(db.RecordState).filter(db.RecordState.source == "datacite").all()
        }
    for row in rows:
        if not row.raw_path or not Path(row.raw_path).exists():
            continue
        text = Path(row.raw_path).read_text(encoding="utf-8")
        start = text.find('identifierType="DOI">')
        if start >= 0:
            value = text[start + len('identifierType="DOI">') : text.find("<", start + 21)]
            if doi := normalise_doi(value):
                dois.add(doi)
    return sorted(dois), known


def _datacite_harvester() -> DataCiteHarvester:
    cfg = load_config()
    src = cfg.sources.get("datacite", {})
    dois, known = _oai_dois()
    return DataCiteHarvester(
        base_url=src.get("base_url", "https://api.datacite.org"),
        page_size=int(src.get("page_size", 100)),
        client_id=src.get("client_id", "cern.zenodo"),
        dois=dois,
        known_dois=known,
        batch_size=int(src.get("doi_batch_size", 50)),
        rate_limit_per_second=float(src.get("rate_limit_per_second", 2.0)),
    )


def _enrichment_targets() -> tuple[list[str], list[str]]:
    """Landing URLs and repository URLs discovered in harvested DataCite JSON."""
    cfg = load_config()
    sample_size = int(cfg.sources.get("landing_jsonld", {}).get("sample_size", 300))
    landing: list[str] = []
    repos: list[str] = []
    db.init_db()
    with db.session_scope() as session:
        rows = (
            session.query(db.RecordState)
            .filter(db.RecordState.source == "datacite", db.RecordState.status == "active")
            .all()
        )
    for row in rows:
        if not row.raw_path or not Path(row.raw_path).exists():
            continue
        try:
            item = json.loads(Path(row.raw_path).read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        attrs = item.get("attributes", {}) or {}
        if (url := attrs.get("url")) and len(landing) < sample_size:
            landing.append(url)
        for rel in attrs.get("relatedIdentifiers", []) or []:
            value = str(rel.get("relatedIdentifier", ""))
            if GITHUB_REPO_RE.search(value):
                repos.append(value)
    return landing, sorted(set(repos))


async def _run_all(slice_name: str, only: str | None) -> None:
    cfg = load_config()
    max_records = cfg.slice_config(slice_name).max_records_per_source

    harvesters: list[Harvester] = []
    if only in (None, "zenodo"):
        harvesters.extend(_oai_harvesters())
    if only in (None, "datacite"):
        harvesters.append(_datacite_harvester())

    for harvester in harvesters:
        cap = getattr(harvester, "max_records", None)
        limit = min(max_records, cap) if cap else max_records
        try:
            await run_harvester(harvester, max_records=limit)
        finally:
            await harvester.aclose()

    if only in (None, "web", "code"):
        landing, repos = _enrichment_targets()
        if landing and only != "code":
            h: Harvester = LandingPageHarvester(landing)
            try:
                await run_harvester(h, max_records=max_records)
            finally:
                await h.aclose()
        if repos:
            rate = float(cfg.sources.get("codemeta", {}).get("rate_limit_per_second", 0.5))
            h = CodeRepoHarvester(repos, rate_limit_per_second=rate)
            try:
                await run_harvester(h, max_records=max_records)
            finally:
                await h.aclose()


@cli_app.command("run")
def run(
    slice: str = typer.Option("default", "--slice", help="Slice name from config.yaml"),
    source: str | None = typer.Option(None, "--source", help="zenodo | datacite | web | code"),
) -> None:
    """Harvest all configured sources incrementally (idempotent)."""
    run_id = new_run_id()
    log.info("harvest run", slice=slice, source=source or "all", run=run_id)
    asyncio.run(_run_all(slice, source))


@cli_app.command("status")
def status() -> None:
    """Show high-water marks and record counts per source."""
    db.init_db()
    with db.session_scope() as session:
        for state in session.query(db.HarvestState).order_by(db.HarvestState.source):
            count = (
                session.query(db.RecordState)
                .filter(db.RecordState.source == state.source, db.RecordState.status == "active")
                .count()
            )
            typer.echo(f"{state.source}\tmark={state.high_water_mark}\tactive_records={count}")


@cli_app.command("reset-mark")
def reset_mark(
    source: str = typer.Argument(help="Harvester source name as shown by `kg harvest status`"),
    to: str = typer.Option("", help="New high-water mark (ISO 8601); empty = harvest from the beginning"),
) -> None:
    """Move a source's high-water mark back, so the next run re-fetches from that date (backfill).
    Unchanged records are still skipped by their content hash."""
    db.init_db()
    with db.session_scope() as session:
        state = session.get(db.HarvestState, source)
        if state is None:
            raise typer.BadParameter(f"unknown source {source!r}")
        previous = state.high_water_mark
        state.high_water_mark = to or None
    typer.echo(json.dumps({"source": source, "previous": previous, "now": to or None}))
