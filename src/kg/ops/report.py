"""Build RESULTS.md sections from stored run statistics and evaluation reports.

Every number in RESULTS.md is produced here from data the pipeline and the
evaluations wrote; each table states the command that regenerates it.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from kg.ops import db
from kg.settings import data_dir


def _load(name: str) -> dict[str, Any] | list[Any] | None:
    path = data_dir("eval") / name
    if not path.exists():
        return None
    data: dict[str, Any] | list[Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _table(header: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def harvest_section() -> str:
    db.init_db()
    with db.session_scope() as session:
        stats = session.query(db.RunStat).filter_by(stage="harvest").order_by(db.RunStat.started_at).all()
        first: dict[str, dict[str, Any]] = {}
        latest: dict[str, dict[str, Any]] = {}
        for row in stats:
            first.setdefault(row.source, row.counts)
            latest[row.source] = row.counts
        active: defaultdict[str, int] = defaultdict(int)
        for source, status in session.query(db.RecordState.source, db.RecordState.status).all():
            if status == "active":
                active[source] += 1
    rows = []
    for source in sorted(first):
        f = first[source]
        rows.append(
            [
                source,
                f.get("fetched", 0),
                f.get("new", 0),
                f.get("failed", 0),
                f.get("duration_seconds", 0),
                active.get(source, 0),
            ]
        )
    total_active = sum(active.values())
    rerun = [
        [
            s,
            c.get("fetched", 0),
            c.get("new", 0),
            c.get("changed", 0),
            c.get("unchanged", 0),
            c.get("deleted", 0),
        ]
        for s, c in sorted(latest.items())
        if c is not first.get(s)
    ]
    text = (
        "### Harvest (first full run per source)\n\n"
        "Command: `uv run kg harvest run --slice default` (then `kg eval report`).\n\n"
        + _table(["source", "fetched", "new", "failed", "seconds", "active records now"], rows)
        + f"\n\nActive records across sources: **{total_active}**.\n"
    )
    if rerun:
        text += (
            "\n#### Latest incremental re-run per source\n\n"
            + _table(["source", "fetched", "new", "changed", "unchanged", "deleted"], rerun)
            + "\n"
        )
    return text


def pipeline_section() -> str:
    db.init_db()
    with db.session_scope() as session:
        rows = []
        for stage in ("map", "validate", "load"):
            row = (
                session.query(db.RunStat)
                .filter_by(stage=stage)
                .order_by(db.RunStat.started_at.desc())
                .first()
            )
            if row is not None:
                seconds = (
                    round((row.finished_at - row.started_at).total_seconds(), 1) if row.finished_at else "?"
                )
                counts = {k: v for k, v in row.counts.items() if not isinstance(v, dict)}
                rows.append([stage, row.run_id, seconds, json.dumps(counts)])
    return (
        "### Pipeline stages (latest run)\n\n"
        "Command: `uv run kg pipeline run --skip-harvest`.\n\n"
        + _table(["stage", "run", "seconds", "counts"], rows)
        + "\n"
    )


def quality_section() -> str:
    from sqlalchemy import func

    db.init_db()
    with db.session_scope() as session:
        latest = session.query(db.QualityScore.run_id).order_by(db.QualityScore.created_at.desc()).first()
        if latest is None:
            return "### Quality\n\nNot measured yet.\n"
        per_source = (
            session.query(db.QualityScore.source, func.count(), func.avg(db.QualityScore.score))
            .filter(db.QualityScore.run_id == latest[0])
            .group_by(db.QualityScore.source)
            .all()
        )
        issue_run = (
            session.query(db.ValidationIssue.run_id).order_by(db.ValidationIssue.created_at.desc()).first()
        )
        issues = (
            session.query(db.ValidationIssue.severity, db.ValidationIssue.message, func.count())
            .filter(db.ValidationIssue.run_id == (issue_run[0] if issue_run else ""))
            .group_by(db.ValidationIssue.severity, db.ValidationIssue.message)
            .order_by(func.count().desc())
            .limit(10)
            .all()
        )
        validate = (
            session.query(db.RunStat)
            .filter_by(stage="validate")
            .order_by(db.RunStat.started_at.desc())
            .first()
        )
    text = "### Validation and quality\n\nCommand: `uv run kg validate run`.\n\n"
    if validate is not None:
        c = validate.counts
        text += (
            f"Records checked: **{c.get('checked')}**, quarantined (SHACL violations): "
            f"**{c.get('quarantined')}**, warnings: **{c.get('warnings')}**.\n\n"
        )
    text += _table(
        ["source", "records scored", "mean quality (0-1)"],
        [[s, n, round(float(a), 3)] for s, n, a in sorted(per_source)],
    )
    text += "\n\nMost frequent SHACL results:\n\n" + _table(
        ["severity", "message", "count"], [[s, m, n] for s, m, n in issues]
    )
    return text + "\n"


def er_section() -> str:
    report = _load("entity_resolution.json")
    if not isinstance(report, dict) or "matchers" not in report:
        return "### Entity resolution\n\nNot measured yet.\n"
    keys = [
        "views_total",
        "views_with_orcid",
        "distinct_orcids",
        "pairs_without_blocking",
        "pairs_with_blocking",
        "blocking_reduction",
        "gold_positive_pairs_all",
        "gold_positive_pairs_in_blocks",
        "blocking_recall_ceiling",
        "train_pairs",
        "test_pairs",
        "test_positives",
        "test_pairs_cross_output",
        "person_pairs",
        "person_pair_positives",
    ]
    text = (
        "### Entity resolution (ORCID masking)\n\n"
        "Command: `uv run kg link eval` (writes data/eval/entity_resolution.json).\n\n"
        + _table(["measure", "value"], [[k, report.get(k)] for k in keys])
        + "\n"
    )
    for title, key in (
        ("Person-pair level (one representative pair per distinct pair of people)", "matchers_person_pairs"),
        ("All test mention pairs", "matchers"),
        ("Test mention pairs not sharing an output", "matchers_cross_output"),
    ):
        if key not in report:
            continue
        rows = []
        for name, table in report[key].items():
            for r in table:
                rows.append([name, r["threshold"], r["p"], r["r"], r["f1"], r["tp"], r["fp"], r["fn"]])
        text += f"\n#### {title}\n\n" + _table(
            ["matcher", "threshold", "P", "R", "F1", "TP", "FP", "FN"], rows
        )
        text += "\n"
    return text


def reasoning_section() -> str:
    rows = _load("cq_inference.json")
    if not isinstance(rows, list):
        return "### Reasoning\n\nNot measured yet.\n"
    table = _table(
        ["competency question", "rows without inference", "rows with inference", "changed"],
        [[r["cq"], r["without_inference"], r["with_inference"], "yes" if r["changed"] else ""] for r in rows],
    )
    return (
        "### Reasoning: competency questions with vs without OWL 2 RL inference\n\n"
        "Command: `uv run kg reason run && uv run kg eval cq-inference`.\n\n" + table + "\n"
    )


def agent_section() -> str:
    report = _load("agent_report.json")
    if not isinstance(report, dict) or "modes" not in report:
        return "### Agent\n\nNot measured yet.\n"
    rows = []
    for mode, m in report["modes"].items():
        rows.append(
            [
                mode,
                m["ex_strict"],
                m["ex_lenient"],
                m["validity"],
                m["repair_rate"],
                m["latency_median_s"],
                m["latency_p95_s"],
                m["llm_calls_mean"],
                m["tokens_mean"],
                m.get("llm_errors", 0),
            ]
        )
    levels = []
    for mode, m in report["modes"].items():
        for level, v in m["by_level"].items():
            levels.append([mode, level, v["n"], v["ex_strict"], v["ex_lenient"]])
    return (
        "### Agent (NL→SPARQL)\n\n"
        f"Command: `uv run kg eval agent` — model `{report.get('model')}`, "
        f"{report.get('questions')} questions.\n\n"
        + _table(
            [
                "context",
                "EX strict %",
                "EX lenient %",
                "valid %",
                "repaired %",
                "median s",
                "p95 s",
                "LLM calls",
                "tokens",
                "LLM errors",
            ],
            rows,
        )
        + "\n\nBy difficulty:\n\n"
        + _table(["context", "level", "n", "EX strict %", "EX lenient %"], levels)
        + f"\n\nTool-selection accuracy: **{report.get('tool_selection_accuracy')}%**; "
        f"refusal accuracy on {len(report.get('refusals', []))} out-of-scope prompts: "
        f"**{report.get('refusal_accuracy')}%**.\n"
    )


def impact_section(max_rows: int = 12) -> str:
    data = _load("impact_examples.json")
    if not isinstance(data, dict):
        return "### Impact examples\n\nNot measured yet.\n"
    text = "### Impact examples\n\nCommand: `uv run kg eval impact-examples` (depth 3).\n"
    for iri, result in data.items():
        start = result["start"]
        rings = Counter(a["ring"] for a in result["affected"])
        links = Counter(a["link_types"][0] for a in result["affected"] if a["link_types"])
        text += (
            f"\n#### {start.get('label') or iri}\n\n`{iri}` — {result['count']} affected entities "
            f"(ring 1: {rings.get(1, 0)}, ring 2: {rings.get(2, 0)}); first-hop link types: "
            + ", ".join(f"{k} {v}" for k, v in links.most_common())
            + ".\n\n"
        )
        rows = []
        for a in result["affected"][:max_rows]:
            path = " → ".join(step["link"] for step in a["path"])
            label = (a.get("label") or "")[:70]
            rows.append([a["ring"], a["distance"], a["score"], path, label])
        text += _table(["ring", "hops", "score", "path", "affected entity"], rows) + "\n"
    return text


def search_section() -> str:
    report = _load("search_report.json")
    if not isinstance(report, dict):
        return "### Hybrid search\n\nNot measured yet.\n"
    rows = []
    for mode, kinds in report["modes"].items():
        for kind in ("known-item", "subject", "all"):
            m = kinds.get(kind)
            if m:
                rows.append(
                    [mode, kind, m["recall@1"], m["recall@5"], m["recall@10"], m["mrr"], m["ndcg@10"]]
                )
    return (
        "### Hybrid search (BM25 vs dense vs RRF hybrid)\n\n"
        f"Command: `uv run kg index run --full && uv run kg index eval` — {report['queries']} queries "
        "(see data/eval/search_queries.json).\n\n"
        + _table(["mode", "queries", "R@1", "R@5", "R@10", "MRR", "NDCG@10"], rows)
        + "\n"
    )


def projection_section() -> str:
    pairs = _load("cypher_vs_sparql.json")
    analytics = _load("graph_analytics.json")
    text = "### Property-graph projection\n\n"
    if isinstance(pairs, list):
        rows = [
            [
                p["id"],
                p.get("cypher_rows"),
                p.get("cypher_ms"),
                p.get("sparql_rows", "—"),
                p.get("sparql_ms")
                if p.get("sparql_ms") is not None
                else (f"timeout {p['sparql_timeout_s']:.0f} s" if p.get("sparql_timeout_s") else "no twin"),
                {True: "yes", False: "NO", None: "—"}[p.get("equal")],
            ]
            for p in pairs
        ]
        text += (
            "Command: `uv run kg project run && uv run kg project compare` "
            "(Neo4j 5.26.4 Community; SPARQL on "
            "embedded Oxigraph).\n\n"
            + _table(["query", "Cypher rows", "Cypher ms", "SPARQL rows", "SPARQL ms", "equal"], rows)
            + "\n"
        )
    if isinstance(analytics, dict):
        keys = [
            "nodes",
            "edges",
            "isolated_people",
            "components",
            "largest_component_nodes",
            "largest_component_share",
            "communities",
            "modularity",
            "betweenness_sample_k",
        ]
        text += (
            "\nCollaboration network — command: `uv run kg project analytics`.\n\n"
            + _table(["measure", "value"], [[k, analytics.get(k)] for k in keys])
            + "\n\nTop betweenness (sampled):\n\n"
            + _table(
                ["person", "betweenness"],
                [[x["name"], x["betweenness"]] for x in analytics["top_betweenness"][:8]],
            )
            + "\n"
        )
    return text


def enrichment_section() -> str:
    r = _load("enrichment_report.json")
    if not isinstance(r, dict):
        return "### Subject enrichment\n\nNot measured yet.\n"
    rows = []
    for label, key in (
        ("(a) classifier, all held-out", "classifier_all_test"),
        ("(a) classifier, LLM sample", "classifier_on_sample"),
        ("(b) LLM choice, LLM sample", "llm_on_sample"),
        ("(c) classifier + LLM verify, LLM sample", "hybrid_on_sample"),
    ):
        m = r.get(key) or {}
        if m:
            rows.append([label, m["p@1"], m["r@1"], m["p@3"], m["r@3"], m["emitted"], m["precision_emitted"]])
    return (
        "### Subject enrichment\n\n"
        f"Command: `uv run kg enrich eval` — {r['labels']} subject labels, {r['train']} training / "
        f"{r['test']} held-out records (split by title group), LLM sample {r['llm_sample']}, "
        f"model `{r.get('model')}`.\n\n"
        + _table(["approach", "P@1", "R@1", "P@3", "R@3", "subjects emitted", "precision of emitted"], rows)
        + "\n"
    )


def _graphrag_tables(r: dict[str, Any]) -> str:
    rows = [
        [
            system,
            m["correctness"],
            m["gold_in_context"],
            m["citation_precision_context"],
            m["faithful_rate"],
            m["latency_median_s"],
            m["tokens_mean"],
        ]
        for system, m in r["by_system"].items()
    ]
    templates = [
        [template, *(systems[s]["correctness"] for s in ("vector", "graph", "hybrid"))]
        for template, systems in r["by_template"].items()
    ]
    return (
        _table(
            [
                "system",
                "gold-name recall",
                "gold in context",
                "citation precision (context)",
                "faithful (LLM judge)",
                "median s",
                "tokens",
            ],
            rows,
        )
        + "\n\nGold-name recall by question template:\n\n"
        + _table(["template", "vector", "graph", "hybrid"], templates)
        + "\n"
    )


def graphrag_section() -> str:
    dev = _load("graphrag_report.json")
    held = _load("graphrag_report_heldout.json")
    out = "### GraphRAG vs vector RAG\n\n"
    if not isinstance(dev, dict) and not isinstance(held, dict):
        return out + "Not measured yet.\n"
    if isinstance(held, dict):
        out += (
            f"**Held-out questions (the result to quote).** Command: `uv run kg graphrag eval --held-out` — "
            f"{held['templated_questions']} questions that were not used while retrieval was developed, gold "
            f"answers by SPARQL, model `{held.get('model')}`.\n\n" + _graphrag_tables(held) + "\n"
        )
    if isinstance(dev, dict):
        out += (
            f"**Development questions.** Command: `uv run kg graphrag eval` — {dev['templated_questions']} "
            "questions on which the retrieval problems were found and fixed, so these scores are not a fair "
            "test.\n\n" + _graphrag_tables(dev)
        )
    return out


def anomaly_section() -> str:
    r = _load("anomaly_report.json")
    if not isinstance(r, dict):
        return "### Anomaly detection\n\nNot measured yet.\n"
    rows = []
    for detector, incidents in r["results"].items():
        for incident, m in incidents.items():
            rows.append(
                [
                    detector,
                    incident,
                    m["trials"],
                    m["incidents_detected"],
                    m["point_precision"],
                    m["point_recall"],
                    m["mean_delay_points"],
                ]
            )
    return (
        "### Anomaly detection\n\n"
        "Command: `uv run kg anomalies eval` — weekly replay of the slice per source "
        + ", ".join(f"{s}: {n} weeks" for s, n in r["sources"].items())
        + "; flags on the clean history: "
        + ", ".join(f"{d} {n}" for d, n in r["flags_on_clean_history"].items())
        + ".\n\n"
        + _table(
            [
                "detector",
                "incident",
                "trials",
                "incidents detected",
                "point precision",
                "point recall",
                "mean delay (weeks)",
            ],
            rows,
        )
        + "\n"
    )


def replica_section() -> str:
    r = _load("replica_comparison.json")
    if not isinstance(r, dict):
        return (
            "### QLever read replica\n\nNot measured on the full slice. "
            "Run `uv run kg load dump`, index with deploy/qlever/Qleverfile, then "
            "`uv run kg load compare-replica`.\n"
        )
    return (
        "### QLever read replica\n\nCommand: `uv run kg load compare-replica`.\n\n"
        + _table(
            ["measure", "value"],
            [
                [k, r[k]]
                for k in (
                    "equal",
                    "oxigraph_median_of_medians_ms",
                    "replica_median_of_medians_ms",
                    "oxigraph_p95_ms",
                    "replica_p95_ms",
                )
            ],
        )
        + "\n"
    )


SECTIONS: dict[str, Callable[[], str]] = {
    "harvest": harvest_section,
    "pipeline": pipeline_section,
    "quality": quality_section,
    "er": er_section,
    "reasoning": reasoning_section,
    "agent": agent_section,
    "impact": impact_section,
    "search": search_section,
    "projection": projection_section,
    "enrichment": enrichment_section,
    "graphrag": graphrag_section,
    "replica": replica_section,
    "anomaly": anomaly_section,
}


def build(sections: list[str] | None = None) -> str:
    parts = [SECTIONS[name]() for name in (sections or list(SECTIONS))]
    return "\n".join(parts)


START = "<!-- generated:start (kg eval report --out RESULTS.md) -->"
END = "<!-- generated:end -->"


def write(path: Path, sections: list[str] | None = None) -> Path:
    """Replace the generated block between the markers (or the whole file if
    it has none), so hand-written analysis around the tables is kept."""
    generated = f"{START}\n\n{build(sections)}\n{END}"
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if START in text and END in text:
            before = text[: text.index(START)]
            after = text[text.index(END) + len(END) :]
            path.write_text(before + generated + after, encoding="utf-8")
            return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(generated + "\n", encoding="utf-8")
    return path
