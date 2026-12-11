"""Subject enrichment: classifier, LLM choice validation, hybrid verification."""

from __future__ import annotations

import json

from kg.agent.llm import MockLLM, UsageMeter
from kg.enrich.evaluate import evaluate, score_enrichment_labels
from kg.enrich.subjects import SubjectClassifier, label_space, llm_choose, llm_verify
from kg.index.documents import SearchDoc
from kg.ontology import ns

OCEAN = ["ocean temperature buoys sea", "sea surface heat ocean", "marine ocean salinity sea water"]
SOFT = ["python package for parsing", "software library code python", "command line tool code package"]


def _docs() -> list[SearchDoc]:
    docs = []
    for i in range(60):
        ocean = i % 2 == 0
        words = OCEAN[i % 3] if ocean else SOFT[i % 3]
        docs.append(
            SearchDoc(
                iri=f"urn:{i}",
                type="Dataset",
                title=f"record {i} {words}",
                description=f"A description about {words} number {i}.",
                subjects=["oceanography"] if ocean else ["research software"],
            )
        )
    return docs


def test_classifier_and_candidates() -> None:
    docs = _docs()
    labels = label_space(docs, min_support=5)
    assert set(labels) == {"oceanography", "research software"}
    clf = SubjectClassifier(labels).fit(docs)
    probe = SearchDoc(iri="urn:x", type="Dataset", title="sea surface ocean temperature", description="buoys")
    assert clf.predict(probe, k=1)[0].label == "oceanography"
    assert clf.candidates(probe, k=1)[0][1] == "oceanography"


def test_llm_choice_is_validated() -> None:
    doc = SearchDoc(
        iri="urn:x", type="Dataset", title="Ocean heat content", description="Measured by floats."
    )
    cands = [(ns.subject_iri(None, "oceanography"), "oceanography")]
    good = json.dumps(
        {"subjects": [{"concept_iri": cands[0][0], "confidence": 0.9, "evidence": "Ocean heat"}]}
    )
    assert llm_choose(MockLLM(lambda m: good), doc, cands, UsageMeter())[0].evidence == "Ocean heat"
    # IRI outside the list, and invented evidence, are both rejected
    off_list = json.dumps(
        {"subjects": [{"concept_iri": "urn:other", "confidence": 0.9, "evidence": "Ocean heat"}]}
    )
    assert llm_choose(MockLLM(lambda m: off_list), doc, cands, UsageMeter()) == []
    fake = json.dumps(
        {"subjects": [{"concept_iri": cands[0][0], "confidence": 0.9, "evidence": "deep trenches"}]}
    )
    assert llm_choose(MockLLM(lambda m: fake), doc, cands, UsageMeter()) == []
    assert llm_choose(MockLLM(lambda m: "not json"), doc, cands, UsageMeter()) == []


def test_llm_verify_keeps_supported_only() -> None:
    docs = _docs()
    clf = SubjectClassifier(label_space(docs, 5)).fit(docs)
    doc = SearchDoc(iri="urn:x", type="Dataset", title="sea surface ocean temperature", description="")
    proposals = clf.predict(doc, k=2)
    verdicts = {
        "verdicts": [
            {
                "concept_iri": proposals[0].concept_iri,
                "keep": True,
                "confidence": 0.8,
                "evidence": "ocean temperature",
            },
            {"concept_iri": proposals[1].concept_iri, "keep": False, "confidence": 0.9, "evidence": ""},
        ]
    }
    kept = llm_verify(MockLLM(lambda m: json.dumps(verdicts)), doc, proposals, UsageMeter())
    assert [p.concept_iri for p in kept] == [proposals[0].concept_iri]


def test_evaluation_report_shape(tmp_path) -> None:  # type: ignore[no-untyped-def]
    report = evaluate(_docs(), llm=None)
    assert report["train"] + report["test"] == report["good_records"]
    assert 0 <= report["classifier_all_test"].get("p@1", 0) <= 1
    csv_path = tmp_path / "e.csv"
    csv_path.write_text(
        "record_iri,title,suggested_subject,concept_iri,score,evidence,my_label\na,b,c,d,0.5,e,1\nf,g,h,i,0.4,j,0\n"
    )
    assert score_enrichment_labels(csv_path) == {"labelled": 2, "correct": 1, "precision": 0.5}


def test_label_without_training_rows_gets_zero_centroid() -> None:
    import numpy as np

    docs = _docs()
    clf = SubjectClassifier(["oceanography", "research software", "unseen label"]).fit(docs)
    assert clf.centroids is not None and not np.isnan(clf.centroids).any()
    probe = SearchDoc(iri="urn:x", type="Dataset", title="ocean sea temperature", description="")
    assert "unseen label" not in [label for _, label in clf.candidates(probe, k=2)]


def test_blank_evidence_is_rejected() -> None:
    from kg.enrich.subjects import _evidence_ok

    assert not _evidence_ok("   ", "Ocean heat content")
    assert not _evidence_ok("", "Ocean heat content")
    assert _evidence_ok("ocean  HEAT", "Ocean heat content")
