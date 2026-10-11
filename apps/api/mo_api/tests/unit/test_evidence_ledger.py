import pytest
from sqlmodel import Session

from mo_api.models.reader_report import (
    GroundingBindingAssessment,
    GroundingReview,
    NarrativeSentenceKind,
)
from mo_api.services.evidence_ledger import (
    LedgerLink,
    apply_grounding_review,
    claim_verdict,
    extract_claims,
    is_critical,
    ledger_rows,
    summarize,
)
from mo_api.storage.report_ledger_repository import ReportLedgerRepository
from mo_api.tests.unit.test_reader_report_validation import _draft


def _claim_anchor(draft):
    claim_location = next(
        s.location for s in draft.sentence_annotations if s.kind is NarrativeSentenceKind.CLAIM
    )
    return next(a for a in draft.claim_anchors if a.location == claim_location)


def _review(draft, claim, status):
    anchor = _claim_anchor(draft)
    return GroundingReview(
        status="pass",
        summary="ok",
        binding_assessments=[
            GroundingBindingAssessment(
                section_key="conclusion",
                location=anchor.location,
                sentence_hash=claim.text_hash,
                claim_id=anchor.claim_id,
                evidence_ids=anchor.evidence_ids,
                relationship=anchor.relationship,
                status=status,
                rationale="r",
            )
        ],
    )


def test_only_evidence_required_sentences_become_claims():
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    assert [c.kind for c in claims] == ["claim"]
    assert claims[0].criticality == "critical"  # conclusion is a critical section (D3)
    assert claims[0].claim_key.startswith("conclusion:")
    assert [(l.evidence_id, l.stance) for l in links] == [("e1", "unverified")]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A 方法在 ImageNet 上达到 85.2% 的准确率。", True),
        ("显存占用 12 GB。", True),
        ("A 比 B 快约两倍。", True),
        ("A 优于 B。", True),
        ("A outperforms B on GLUE.", True),
        ("A 的核心思想是把注意力分解为两步。", False),
        ("该方法发表于 2023 年。", False),
        ("依赖 PyTorch 2.1.0。", False),
    ],
)
def test_method_comparison_criticality(text, expected):
    assert is_critical("method_comparison", text, (), set()) is expected
    assert is_critical("research_landscape", text, (), set()) is False
    assert is_critical("conclusion", text, (), set()) is True


def test_claim_keys_are_unique_and_stable():
    draft = _draft("conclusion").model_copy(deep=True)
    for annotation in draft.sentence_annotations:
        annotation.kind = NarrativeSentenceKind.CLAIM
    first, _ = extract_claims({"conclusion": draft})
    second, _ = extract_claims({"conclusion": draft.model_copy(deep=True)})
    assert [c.claim_key for c in first] == [c.claim_key for c in second]
    assert len({c.claim_key for c in first}) == len(first) == 8


def test_grounding_review_supported_maps_to_supports():
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    judged = apply_grounding_review(claims, links, _review(draft, claims[0], "supported"))
    assert [(l.stance, l.judge) for l in judged] == [("supports", "grounding_review_v1")]
    verdicts, summary = summarize(claims, judged)
    assert set(verdicts.values()) == {"supported"}
    assert summary.level == "reader_ready"


def test_unsupported_or_unjudged_critical_claim_blocks_in_shadow():
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    judged = apply_grounding_review(claims, links, _review(draft, claims[0], "unsupported"))
    assert [l.stance for l in judged] == ["neutral"]
    assert summarize(claims, judged)[1].level == "blocked"
    assert summarize(claims, links)[1].unverified_links == 1


def test_integrity_codes_always_block():
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    judged = apply_grounding_review(claims, links, _review(draft, claims[0], "supported"))
    assert summarize(claims, judged, integrity_codes=["EVIDENCE_TASK_MISMATCH"])[1].level == "blocked"


def test_verdict_precedence_and_thresholds():
    refute = LedgerLink("k", "e1", "c", "support", stance="refutes", confidence=0.9)
    support = LedgerLink("k", "e2", "c", "support", stance="supports", confidence=0.99)
    weak = LedgerLink("k", "e3", "c", "support", stance="supports", confidence=0.3)
    assert claim_verdict([refute, support]) == "contradicted"
    assert claim_verdict([support]) == "supported"
    assert claim_verdict([weak]) == "insufficient"
    assert claim_verdict([]) == "insufficient"


def test_ledger_rows_round_trip(engine):
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    verdicts, _ = summarize(claims, links)
    claim_rows, link_rows = ledger_rows(
        snapshot_id="s1", task_id="t1", claims=claims, links=links, verdicts=verdicts
    )
    with Session(engine) as session:
        repo = ReportLedgerRepository(session)
        repo.add_claims(claim_rows)
        repo.add_links(link_rows)
        session.commit()
        assert [r.verdict for r in repo.list_claims("s1")] == ["insufficient"]
        assert repo.stance_counts("s1") == {"unverified": 1}
        assert repo.list_claims("other") == []
