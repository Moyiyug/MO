import pytest

from mo_api.models.reader_report import (
    GroundingBindingAssessment,
    GroundingReview,
    NarrativeSentenceKind,
)
from mo_api.services.evidence_ledger import (
    extract_claims,
    is_critical,
)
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
