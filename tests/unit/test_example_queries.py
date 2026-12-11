"""Every example query must parse and return rows on the fixture graph."""

from __future__ import annotations

from pathlib import Path

import pytest
from rdflib import Dataset

EX_DIR = Path(__file__).parents[2] / "queries" / "examples"
EX_FILES = sorted(EX_DIR.glob("ex*.rq"))


@pytest.fixture(scope="module")
def graph() -> Dataset:
    ds = Dataset(default_union=True)
    ds.parse(Path(__file__).parents[1] / "fixtures" / "sample_graph.trig", format="trig")
    return ds


def test_example_query_count() -> None:
    assert len(EX_FILES) == 25


@pytest.mark.parametrize("ex_file", EX_FILES, ids=[f.stem for f in EX_FILES])
def test_example_query_runs(graph: Dataset, ex_file: Path) -> None:
    rows = list(graph.query(ex_file.read_text(encoding="utf-8")))
    assert rows, f"{ex_file.name} returned no rows on the fixture graph"
