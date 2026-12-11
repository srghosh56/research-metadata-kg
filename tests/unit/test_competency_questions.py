"""Every competency question must parse and return rows on the fixture graph."""

from __future__ import annotations

from pathlib import Path

import pytest
from rdflib import Dataset

CQ_DIR = Path(__file__).parents[2] / "queries" / "cq"
CQ_FILES = sorted(CQ_DIR.glob("cq*.rq"))


@pytest.fixture(scope="module")
def graph(request) -> Dataset:  # type: ignore[no-untyped-def]
    ds = Dataset(default_union=True)
    ds.parse(Path(__file__).parents[1] / "fixtures" / "sample_graph.trig", format="trig")
    return ds


def test_cq_files_exist() -> None:
    assert len(CQ_FILES) == 20


@pytest.mark.parametrize("cq_file", CQ_FILES, ids=[f.stem for f in CQ_FILES])
def test_competency_question_answers_on_fixture(graph: Dataset, cq_file: Path) -> None:
    query = cq_file.read_text(encoding="utf-8")
    assert query.startswith("# CQ:"), f"{cq_file.name} must state its question in a comment"
    rows = list(graph.query(query))
    assert rows, f"{cq_file.name} returned no rows on the fixture graph"
