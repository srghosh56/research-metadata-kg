"""Loader: named graphs per record, PROV-O lineage, diffs and dumps."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from rdflib import Dataset, Graph, Literal, URIRef
from rdflib.namespace import PROV, RDF, XSD

from kg import __version__
from kg.load.store import EmbeddedStore, open_store
from kg.logging import current_run_id, get_logger
from kg.ontology import ns
from kg.ops import db
from kg.settings import PROJECT_ROOT, data_dir

log = get_logger(__name__)

ONTOLOGY_GRAPH = f"{ns.RMKGI}graph/ontology"
LINKSET_GRAPH = f"{ns.RMKGI}graph/linkset"
CURATION_GRAPH = f"{ns.RMKGI}graph/curation"
PROV_GRAPH = f"{ns.RMKGI}graph/prov"
INFERRED_GRAPH = f"{ns.RMKGI}graph/inferred"


def _quarantined_stems(quarantine_dir: Path) -> set[str]:
    return {p.stem for p in quarantine_dir.glob("**/*.ttl")}


def _record_meta(ttl_path: Path) -> tuple[str, str]:
    """(record_id, entity_iri) from the mapped file's header comment."""
    meta = read_header(ttl_path)
    return meta.get("record", ttl_path.stem), meta.get("entity", "")


def read_header(ttl_path: Path) -> dict[str, str]:
    """Parse `# source=… record=… entity=… raw=…` written by the mapper.
    Values never contain spaces, so each runs up to the next space."""
    with ttl_path.open(encoding="utf-8") as fh:
        first = fh.readline().strip()
    out: dict[str, str] = {}
    if first.startswith("#"):
        for token in first[1:].split():
            key, sep, value = token.partition("=")
            if sep and key in {"source", "record", "entity", "raw", "mapper"}:
                out[key] = value
    return out


def run_load(store: EmbeddedStore | None = None) -> dict[str, int]:
    """Load all validated mapped records + support graphs. Idempotent."""
    run_id = current_run_id()
    store = store or open_store()
    mapped_dir = data_dir("mapped")
    quarantined = _quarantined_stems(data_dir("quarantine"))
    db.init_db()

    started = db.utcnow()
    counts = {"graphs_loaded": 0, "graphs_unchanged": 0, "graphs_removed": 0, "added": 0, "removed": 0}
    prov = Graph()
    prov.bind("prov", PROV)
    run_node = URIRef(ns.run_iri(run_id))
    prov.add((run_node, RDF.type, PROV.Activity))
    prov.add((run_node, PROV.startedAtTime, Literal(started.isoformat(), datatype=XSD.dateTime)))
    prov.add((run_node, URIRef("https://w3id.org/rmkg/ontology#softwareVersion"), Literal(__version__)))

    with db.session_scope() as session:
        # deletions: records tombstoned in the state table lose their graph
        for row in session.query(db.RecordState).filter_by(status="deleted").all():
            graph_iri = ns.graph_iri(row.source, row.record_id)
            removed = store.drop_graph(graph_iri)
            if removed:
                counts["graphs_removed"] += 1
                counts["removed"] += removed
                session.add(
                    db.GraphDiff(
                        run_id=run_id, source=row.source, graph_iri=graph_iri, added=0, removed=removed
                    )
                )

        deleted = {
            (r.source, r.record_id) for r in session.query(db.RecordState).filter_by(status="deleted").all()
        }
        for ttl_path in sorted(mapped_dir.glob("**/*.ttl")):
            if ttl_path.stem in quarantined:
                continue
            meta = read_header(ttl_path)
            source = meta.get("source", ttl_path.parent.name)
            record_id, entity = _record_meta(ttl_path)
            if (source, record_id) in deleted:
                continue
            graph_iri = ns.graph_iri(source, record_id)
            turtle = ttl_path.read_text(encoding="utf-8")

            before = store.graph_size(graph_iri)
            removed, added = store.replace_graph(graph_iri, turtle)
            if before == added and removed == added:
                counts["graphs_unchanged"] += 1
            else:
                counts["graphs_loaded"] += 1
                counts["added"] += added
                counts["removed"] += removed
                session.add(
                    db.GraphDiff(
                        run_id=run_id,
                        source=source,
                        graph_iri=graph_iri,
                        entity_iri=entity or None,
                        added=added,
                        removed=removed,
                    )
                )
            g_node = URIRef(graph_iri)
            prov.add((g_node, PROV.wasGeneratedBy, run_node))
            prov.add((g_node, PROV.wasDerivedFrom, URIRef("file://" + str(ttl_path.resolve()))))

        # support graphs: ontology, linkset, curation
        ontology_ttl = (PROJECT_ROOT / "ontology" / "rmkg.ttl").read_text(encoding="utf-8")
        store.replace_graph(ONTOLOGY_GRAPH, ontology_ttl)
        sameas = data_dir("linked") / "sameas.ttl"
        org_sameas = data_dir("linked") / "org_sameas.ttl"
        linkset = ""
        for p in (sameas, org_sameas):
            if p.exists():
                linkset += p.read_text(encoding="utf-8") + "\n"
        if linkset:
            store.replace_graph(LINKSET_GRAPH, linkset)
        curation_path = data_dir("curation") / "curation.trig"
        if curation_path.exists():
            ds = Dataset()
            ds.parse(curation_path, format="trig")
            merged = Graph()
            for g in ds.graphs():
                for triple in g:
                    merged.add(triple)
            store.replace_graph(CURATION_GRAPH, merged.serialize(format="turtle"))

        finished = db.utcnow()
        prov.add((run_node, PROV.endedAtTime, Literal(finished.isoformat(), datatype=XSD.dateTime)))
        for key, value in counts.items():
            prov.add(
                (
                    run_node,
                    URIRef(f"https://w3id.org/rmkg/ontology#{key}"),
                    Literal(value, datatype=XSD.integer),
                )
            )
        # prov accumulates across runs: merge with what is already there
        existing = store.query(f"SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{PROV_GRAPH}> {{ ?s ?p ?o }} }}")
        prov_existing = Graph()
        if existing and int(existing[0].get("n", "0")) > 0:
            rows = store.query(f"SELECT ?s ?p ?o WHERE {{ GRAPH <{PROV_GRAPH}> {{ ?s ?p ?o }} }}")
            _ = rows  # merged via re-serialisation below is lossy for literals; keep triples instead
            prov_existing = store.rdflib_graph(PROV_GRAPH)
        for triple in prov_existing:
            prov.add(triple)
        store.replace_graph(PROV_GRAPH, prov.serialize(format="turtle"))

        session.add(
            db.RunStat(
                run_id=run_id,
                source="all",
                stage="load",
                started_at=started,
                finished_at=finished,
                counts=dict(counts),
            )
        )

    log.info("load done", counts=counts)
    return counts


def dump(store: EmbeddedStore | None = None) -> Path:
    store = store or open_store()
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    path = data_dir("dumps") / f"rmkg_{stamp}.nq"
    n = store.dump_nquads(path)
    log.info("dumped", path=str(path), quads=n)
    return path


def diff_report(run_id: str) -> dict[str, dict[str, int]]:
    """Triples added/removed per source for one run."""
    db.init_db()
    out: dict[str, dict[str, int]] = {}
    with db.session_scope() as session:
        for row in session.query(db.GraphDiff).filter_by(run_id=run_id).all():
            agg = out.setdefault(row.source, {"added": 0, "removed": 0, "graphs": 0})
            agg["added"] += row.added
            agg["removed"] += row.removed
            agg["graphs"] += 1
    return out


def write_run_diff(run_id: str) -> Path:
    report = diff_report(run_id)
    path = data_dir("runs") / f"{run_id}_diff.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path
