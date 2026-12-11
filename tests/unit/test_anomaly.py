"""Anomaly detection: detectors, injection and evaluation on a synthetic history."""

from __future__ import annotations

import random

from kg.ops.anomaly import FEATURES, History, Point, evaluate, inject, isolation_forest_flags, robust_z_flags


def _history(n: int = 40, seed: int = 1) -> History:
    rng = random.Random(seed)
    points = []
    for i in range(n):
        feats = {f: 0.8 + rng.uniform(-0.03, 0.03) for f in FEATURES}
        feats["volume"] = 100 + rng.uniform(-10, 10)
        feats["violation_rate"] = 0.02 + rng.uniform(-0.005, 0.005)
        points.append(Point("s", f"2024-W{i:02d}", feats))
    return History({"s": points})


def test_clean_history_false_alarm_rate_is_bounded() -> None:
    h = _history()
    assert sum(robust_z_flags(h.matrix("s"))) <= 0.1 * 40


def test_injected_incidents_are_detected() -> None:
    h = _history()
    for incident in ("field_dropped", "volume_spike", "licence_renamed"):
        injected = inject(h, "s", incident, start=25)
        flags = robust_z_flags(injected.matrix("s"))
        assert flags[25], incident
        assert injected.points["s"][25].anomalous and not h.points["s"][25].anomalous  # copy, not in place


def test_isolation_forest_and_evaluation_report() -> None:
    h = _history()
    assert len(isolation_forest_flags(h.matrix("s"))) == 40
    report = evaluate(h)
    z = report["results"]["robust_z"]["volume_spike"]
    assert z["trials"] == 3 and z["incidents_detected"] == 3 and z["mean_delay_points"] == 0
