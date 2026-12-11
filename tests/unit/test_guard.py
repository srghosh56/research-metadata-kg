"""SPARQL guard tests."""

from __future__ import annotations

import pytest

from kg.load.guard import GuardError, guard, run_with_timeout


def test_adds_missing_prefixes_and_limit() -> None:
    g = guard("SELECT ?d WHERE { ?d a rmkg:Dataset }", limit=50)
    assert g.form == "SELECT"
    assert "PREFIX rmkg:" in g.sparql
    assert g.sparql.rstrip().endswith("LIMIT 50")


def test_caps_large_limit() -> None:
    g = guard("SELECT ?d WHERE { ?d a rmkg:Dataset } LIMIT 100000", limit=200)
    assert "LIMIT 200" in g.sparql and "100000" not in g.sparql


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("INSERT DATA { <urn:a> <urn:b> <urn:c> }", "syntax"),
        ("DELETE WHERE { ?s ?p ?o }", "syntax"),
        ("SELECT ?s WHERE { SERVICE <http://x> { ?s ?p ?o } }", "SERVICE"),
        ("SELECT ?s WHERE { ?s a rmkg:Banana }", "unknown ontology term"),
        ("SELECT ?s WHERE { ?s foo:bar ?o }", "unknown prefix"),
        ("CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }", "not allowed"),
        ("SELECT ?s WHERE { ?s ?p ", "syntax"),
    ],
)
def test_rejections(query: str, reason: str) -> None:
    with pytest.raises(GuardError, match=reason):
        guard(query)


def test_construct_allowed_when_requested() -> None:
    assert guard("CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }", allow_graph_forms=True).form == "CONSTRUCT"


def test_strings_do_not_trigger_prefix_checks() -> None:
    g = guard('SELECT ?t WHERE { ?o rmkg:title ?t FILTER(CONTAINS(?t, "foo:bar")) }')
    assert g.form == "SELECT"


def test_wrong_namespace_for_known_prefix_rejected() -> None:
    with pytest.raises(GuardError, match="must be"):
        guard("PREFIX rmkg: <http://evil.example/> SELECT ?s WHERE { ?s ?p ?o }")


def test_timeout() -> None:
    import time

    with pytest.raises(TimeoutError):
        run_with_timeout(lambda: time.sleep(1), 0.05)
    assert run_with_timeout(lambda: 42, 1) == 42


def test_abandoned_queries_do_not_block_new_ones() -> None:
    import threading
    import time

    from kg.load import guard as g

    release = threading.Event()
    # fill every slot with "stuck" queries that time out
    for _ in range(g.MAX_CONCURRENT_QUERIES):
        with pytest.raises(TimeoutError):
            g.run_with_timeout(release.wait, 0.01)
    # saturated: fail fast instead of waiting behind them
    start = time.perf_counter()
    with pytest.raises(TimeoutError, match="store busy"):
        g.run_with_timeout(lambda: 1, 1, wait_for_slot=0.05)
    assert time.perf_counter() - start < 1
    release.set()  # the stuck queries finish and free their slots
    time.sleep(0.05)
    assert g.run_with_timeout(lambda: 42, 1) == 42


def test_errors_propagate() -> None:
    def boom() -> int:
        raise ValueError("bad query")

    with pytest.raises(ValueError, match="bad query"):
        run_with_timeout(boom, 1)
