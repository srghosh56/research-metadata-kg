"""Anomaly detection on pipeline time series.

History: the harvested records are replayed in weekly buckets of their
source datestamps (OAI `datestamp`, DataCite `updated`), per source family.
Each bucket is one "run" with features: record volume, change rate (share of
records that are later versions), per-field coverage from the mapped graphs
(title, description, licence, subject, creator ORCID, date), SHACL violation
rate and mean quality score from the latest validation run.

Detectors: a robust z-score (median/MAD over a trailing window) per feature,
and an IsolationForest over the feature vectors. Synthetic incidents are
injected into a copy of the history to measure detection precision/recall
and delay.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from kg.logging import get_logger
from kg.ops import db
from kg.settings import data_dir

log = get_logger(__name__)

FEATURES = [
    "volume",
    "change_rate",
    "cov_title",
    "cov_description",
    "cov_licence",
    "cov_subject",
    "cov_orcid",
    "cov_date",
    "violation_rate",
    "quality_mean",
]
_DATESTAMP_XML = re.compile(r"<datestamp>([^<]+)</datestamp>")
_RMKG = "https://w3id.org/rmkg/ontology#"


@dataclass
class Point:
    source: str
    week: str  # ISO year-week
    features: dict[str, float]
    anomalous: bool = False  # ground truth (injected)
    incident: str | None = None


@dataclass
class History:
    points: dict[str, list[Point]] = field(default_factory=dict)  # source -> chronological points

    def matrix(self, source: str) -> np.ndarray[Any, Any]:
        """Feature matrix; volume is count data and enters as log(1 + volume),
        so a 5x spike is a fixed shift whatever the source's usual volume."""
        m = np.array([[p.features[f] for f in FEATURES] for p in self.points[source]], dtype=float)
        m[:, FEATURES.index("volume")] = np.log1p(m[:, FEATURES.index("volume")])
        return m


def _family(source: str) -> str:
    if source.startswith("zenodo_oai"):
        return "zenodo_oai:" + source.rsplit(":", 1)[-1]
    return source


def _datestamp(raw: str) -> dt.date | None:
    match = _DATESTAMP_XML.search(raw[:2000])
    value = match.group(1) if match else None
    if value is None and raw.lstrip().startswith("{"):
        try:
            value = json.loads(raw).get("attributes", {}).get("updated")
        except json.JSONDecodeError:
            value = None
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value[:10])
    except ValueError:
        return None


def _record_fields(mapped: Path) -> dict[str, bool]:
    import pyoxigraph as ox

    predicates: set[str] = set()
    creators_with_orcid = False
    for triple in ox.parse(path=str(mapped), format=ox.RdfFormat.TURTLE):
        pred = triple.predicate.value
        predicates.add(pred)
        if pred == _RMKG + "orcid":
            creators_with_orcid = True
    return {
        "cov_title": _RMKG + "title" in predicates,
        "cov_description": _RMKG + "description" in predicates,
        "cov_licence": _RMKG + "license" in predicates,
        "cov_subject": _RMKG + "about" in predicates,
        "cov_orcid": creators_with_orcid,
        "cov_date": bool({_RMKG + "publicationYear", _RMKG + "dateIssued"} & predicates),
        "change": _RMKG + "isVersionOf" in predicates,
    }


def build_history(min_records: int = 20, since: dt.date = dt.date(2020, 1, 1)) -> History:
    """Weekly replay of the real harvested slice (see module docstring)."""
    from kg.load.run import read_header
    from kg.map.cli import mapped_path

    db.init_db()
    with db.session_scope() as session:
        rows = session.query(db.RecordState).filter(db.RecordState.status == "active").all()
        latest_validate = (
            session.query(db.ValidationIssue.run_id).order_by(db.ValidationIssue.created_at.desc()).first()
        )
        violated = {
            (r.source, r.record_id)
            for r in session.query(db.ValidationIssue).filter_by(
                run_id=latest_validate[0] if latest_validate else "", severity="violation"
            )
        }
        latest_quality = (
            session.query(db.QualityScore.run_id).order_by(db.QualityScore.created_at.desc()).first()
        )
        quality = {
            (q.source, q.record_id): q.score
            for q in session.query(db.QualityScore).filter_by(
                run_id=latest_quality[0] if latest_quality else ""
            )
        }

    buckets: dict[tuple[str, str], list[dict[str, float]]] = defaultdict(list)
    for row in rows:
        if row.source in {"landing_jsonld", "codemeta"} or row.source.endswith("oai_datacite"):
            continue  # sampled / duplicate views of the same records
        if not row.raw_path or not Path(row.raw_path).exists():
            continue
        stamp = _datestamp(Path(row.raw_path).read_text(encoding="utf-8", errors="replace"))
        mapped = mapped_path(row.source, row.record_id)
        if stamp is None or stamp < since or not mapped.exists():
            continue
        meta = read_header(mapped)
        key_source = meta.get("source", row.source).replace(":", "__")
        fields = _record_fields(mapped)
        year, week, _ = stamp.isocalendar()
        record = {k: float(v) for k, v in fields.items()}
        record["violation"] = float(
            (key_source, row.record_id) in violated or (row.source, row.record_id) in violated
        )
        record["quality"] = quality.get(
            (key_source, row.record_id), quality.get((row.source, row.record_id), np.nan)
        )
        buckets[(_family(row.source), f"{year}-W{week:02d}")].append(record)

    history = History()
    for (source, week_key), records in sorted(buckets.items()):
        if len(records) < min_records:
            continue
        qualities = [r["quality"] for r in records if not np.isnan(r["quality"])]
        feats = {
            "volume": float(len(records)),
            "change_rate": float(np.mean([r["change"] for r in records])),
            "violation_rate": float(np.mean([r["violation"] for r in records])),
            "quality_mean": float(np.mean(qualities)) if qualities else 0.0,
        }
        for f in ("cov_title", "cov_description", "cov_licence", "cov_subject", "cov_orcid", "cov_date"):
            feats[f] = float(np.mean([r[f] for r in records]))
        history.points.setdefault(source, []).append(Point(source, week_key, feats))
    return history


# ------------------------------------------------------------------ incidents

INCIDENTS = {
    "field_dropped": "a source stops sending descriptions (coverage falls to 0)",
    "volume_spike": "a source suddenly sends 5x its usual volume (e.g. a re-export)",
    "licence_renamed": "the licence field is renamed upstream, so the crosswalk no longer finds it",
}


def inject(history: History, source: str, incident: str, start: int, length: int = 4) -> History:
    """Copy of the history with an incident starting at point `start`."""
    out = copy.deepcopy(history)
    points = out.points[source]
    for p in points[start : start + length]:
        p.anomalous, p.incident = True, incident
        f = p.features
        if incident == "field_dropped":
            f["cov_description"] = 0.0
            f["quality_mean"] = max(0.0, f["quality_mean"] - 0.4 * 0.25)  # description is 1/4 of completeness
        elif incident == "volume_spike":
            f["volume"] *= 5
        elif incident == "licence_renamed":
            f["cov_licence"] = 0.0
            f["quality_mean"] = max(0.0, f["quality_mean"] - 0.2)  # licence weight in the quality score
            f["violation_rate"] = f["violation_rate"]  # licence absence is a SHACL warning, not a violation
        else:
            raise ValueError(incident)
    return out


# ------------------------------------------------------------------ detectors


def robust_z_flags(
    matrix: np.ndarray[Any, Any], window: int = 12, threshold: float = 3.5, warmup: int = 8
) -> list[bool]:
    """Flag a point if any feature's robust z-score against the trailing
    window exceeds the threshold: z = 0.6745 * (x - median) / MAD."""
    flags = []
    for i in range(len(matrix)):
        past = matrix[max(0, i - window) : i]
        if len(past) < warmup:  # MAD over a handful of points is too unstable to trust
            flags.append(False)
            continue
        med = np.median(past, axis=0)
        mad = np.median(np.abs(past - med), axis=0)
        scale = np.where(mad > 1e-9, mad, np.maximum(np.abs(med) * 0.05, 1e-3))
        z = 0.6745 * np.abs(matrix[i] - med) / scale
        flags.append(bool(np.any(z > threshold)))
    return flags


def isolation_forest_flags(
    matrix: np.ndarray[Any, Any], contamination: float = 0.05, seed: int = 0
) -> list[bool]:
    from sklearn.ensemble import IsolationForest

    if len(matrix) < 8:
        return [False] * len(matrix)
    scaled = (matrix - matrix.mean(axis=0)) / np.maximum(matrix.std(axis=0), 1e-9)
    model = IsolationForest(contamination=contamination, random_state=seed).fit(scaled)
    return [bool(v == -1) for v in model.predict(scaled)]


DETECTORS: dict[str, Callable[[np.ndarray[Any, Any]], list[bool]]] = {
    "robust_z": robust_z_flags,
    "isolation_forest": isolation_forest_flags,
}


def evaluate(history: History, starts_per_source: int = 3, length: int = 4) -> dict[str, Any]:
    """Inject every incident at several positions per source; score detectors
    on point-level precision/recall and detection delay (points after onset)."""
    results: dict[str, dict[str, dict[str, float | None]]] = {}
    baseline_false_positives: dict[str, int] = {}
    for det_name, det in DETECTORS.items():
        baseline_false_positives[det_name] = sum(
            sum(det(history.matrix(s))) for s in history.points if len(history.points[s]) >= 20
        )
        for incident in INCIDENTS:
            tp = fp = fn = 0
            delays: list[int] = []
            detected = trials = 0
            for source, points in history.points.items():
                n = len(points)
                if n < 20:
                    continue
                for k in range(starts_per_source):
                    start = int(n * (0.5 + 0.15 * k))
                    if start + length > n:
                        continue
                    trials += 1
                    injected = inject(history, source, incident, start, length)
                    flags = det(injected.matrix(source))
                    truth = [p.anomalous for p in injected.points[source]]
                    tp += sum(f and t for f, t in zip(flags, truth, strict=True))
                    fp += sum(f and not t for f, t in zip(flags, truth, strict=True))
                    fn += sum(t and not f for f, t in zip(flags, truth, strict=True))
                    hit = next((i - start for i in range(start, start + length) if flags[i]), None)
                    if hit is not None:
                        detected += 1
                        delays.append(hit)
            precision = tp / (tp + fp) if tp + fp else 0.0
            recall = tp / (tp + fn) if tp + fn else 0.0
            results.setdefault(det_name, {})[incident] = {
                "trials": trials,
                "incidents_detected": detected,
                "point_precision": round(precision, 3),
                "point_recall": round(recall, 3),
                "mean_delay_points": round(float(np.mean(delays)), 2) if delays else None,
            }
    report = {
        "sources": {s: len(p) for s, p in history.points.items()},
        "features": FEATURES,
        "incidents": INCIDENTS,
        "flags_on_clean_history": baseline_false_positives,
        "results": results,
    }
    (data_dir("eval") / "anomaly_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def detect_current(history: History) -> list[dict[str, Any]]:
    """Flags on the real (un-injected) history, for alerts and the dashboard."""
    alerts = []
    for source, points in history.points.items():
        flags = robust_z_flags(History({source: points}).matrix(source))
        for p, flag in zip(points, flags, strict=True):
            if flag:
                alerts.append({"source": source, "week": p.week, "features": p.features})
    (data_dir("eval") / "anomalies_current.json").write_text(json.dumps(alerts, indent=1), encoding="utf-8")
    return alerts
