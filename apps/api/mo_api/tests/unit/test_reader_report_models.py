from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from mo_api.models.reader_report import (
    GlobalEditResult,
    GroundingBindingAssessment,
    GroundingReview,
    GroundingReviewIssue,
    NarrativeClaimAnchor,
    NarrativeParagraph,
    NarrativeSentence,
    NarrativeSentenceLocation,
    NarrativeSectionDraft,
    NarrativeSectionGeneration,
    PedagogyReview,
    PedagogyReviewIssue,
    ReaderReportChapterPlan,
    ReaderReportOutline,
    ReportConclusionStatus,
    ReviewSeverity,
)
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS, ReportSnapshot
from mo_api.models.research_artifact import CoverageGap, DecisionTrigger, Recommendation


@pytest.fixture
def old_snapshot_json() -> dict:
    return {
        "id": "snapshot-old",
        "task_id": "task-old",
        "version": 1,
        "schema_version": "1.0",
        "report_template": "method_selection",
        "artifact_references": [],
        "sections": [],
        "markdown": "# Historical report",
        "status": "draft",
        "provenance": {
            "renderer_name": "v3",
            "renderer_version": "1",
            "source_fingerprint": "sha256:old",
        },
        "created_at": datetime.now(timezone.utc),
    }


def _chapter_plans() -> list[ReaderReportChapterPlan]:
    return [
        ReaderReportChapterPlan(
            section_key=key,
            purpose=f"teach {key}",
            questions=[f"what is {key}?"],
            concepts=["concept"],
            allowed_artifact_types=[],
            required_claim_ids=[],
            required_evidence_topics=[],
            planned_examples=[],
            previous_connection=None,
            next_connection=None,
            forbidden_overclaims=[],
            required_ideas=["mechanism", "trade-off"],
        )
        for key in CANONICAL_SECTION_KEYS
    ]


def test_outline_requires_each_canonical_section_exactly_once() -> None:
    outline = ReaderReportOutline(
        title="Reader report",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["understand the mechanism"],
        prerequisite_concepts=[],
        core_terms=["mechanism"],
        central_question="What can be concluded?",
        argument_thesis="Evidence permits a bounded conclusion.",
        chapter_plans=_chapter_plans(),
        common_misconceptions=[],
        expected_conclusion_status=ReportConclusionStatus.CONDITIONAL,
        evidence_gap_summary=[],
        language="en",
    )

    assert [item.section_key for item in outline.chapter_plans] == list(
        CANONICAL_SECTION_KEYS
    )


def test_outline_rejects_missing_section() -> None:
    with pytest.raises(ValidationError, match="canonical section"):
        ReaderReportOutline(
            title="Invalid",
            audience_level="undergraduate_and_graduate",
            learning_objectives=["learn"],
            prerequisite_concepts=[],
            core_terms=[],
            central_question="Question",
            argument_thesis="Thesis",
            chapter_plans=[],
            common_misconceptions=[],
            expected_conclusion_status=ReportConclusionStatus.INSUFFICIENT,
            evidence_gap_summary=["No direct evidence"],
            language="en",
        )


def test_insufficient_outline_does_not_require_a_recommendation() -> None:
    outline = ReaderReportOutline(
        title="Inconclusive reader report",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["identify the evidence gap"],
        prerequisite_concepts=[],
        core_terms=[],
        central_question="What remains unknown?",
        argument_thesis="Available evidence does not support a recommendation.",
        chapter_plans=_chapter_plans(),
        common_misconceptions=[],
        expected_conclusion_status=ReportConclusionStatus.INSUFFICIENT,
        evidence_gap_summary=["No direct comparison evidence is available."],
        language="en",
    )

    assert outline.expected_conclusion_status is ReportConclusionStatus.INSUFFICIENT


def test_narrative_anchor_requires_pending_or_evidence() -> None:
    with pytest.raises(ValidationError, match="evidence"):
        NarrativeClaimAnchor(
            paragraph_anchor="p1",
            claim_id="claim-1",
            evidence_ids=[],
            label="fact",
            relationship="support",
            requires_user_review=False,
        )


def test_narrative_anchor_rejects_empty_claim_id() -> None:
    with pytest.raises(ValidationError, match="claim_id"):
        NarrativeClaimAnchor(
            paragraph_anchor="p1",
            claim_id="",
            evidence_ids=[],
            label="pending",
            relationship="gap",
            requires_user_review=True,
        )


def test_narrative_section_rejects_duplicate_paragraph_anchors() -> None:
    with pytest.raises(ValidationError, match="paragraph"):
        NarrativeSectionDraft(
            section_key="conclusion",
            title="Conclusion",
            lead="Lead",
            paragraphs=[
                NarrativeParagraph(anchor="p1", text="First."),
                NarrativeParagraph(anchor="p1", text="Second."),
            ],
        )


def test_narrative_section_rejects_dangling_claim_anchor() -> None:
    with pytest.raises(ValidationError, match="paragraph"):
        NarrativeSectionDraft(
            section_key="conclusion",
            title="Conclusion",
            lead="Lead",
            paragraphs=[NarrativeParagraph(anchor="p1", text="First.")],
            claim_anchors=[
                NarrativeClaimAnchor(
                    paragraph_anchor="missing",
                    claim_id="pending-claim",
                    evidence_ids=[],
                    label="pending",
                    relationship="gap",
                    requires_user_review=True,
                )
            ],
        )


def test_grounding_review_issue_uses_machine_locations_and_bounded_revision() -> None:
    issue = GroundingReviewIssue(
        issue_code="CLAIM_EVIDENCE_MISSING",
        severity=ReviewSeverity.CRITICAL,
        section_key="conclusion",
        paragraph_anchor="p1",
        claim_id="claim-1",
        revision_instruction="Add the supplied evidence reference or mark the claim pending.",
        message="The claim has no evidence anchor.",
        evidence_ids=["e1"],
    )
    review = GroundingReview(
        status="needs_revision",
        summary="One evidence correction is required.",
        issues=[issue],
    )

    assert review.review_kind == "grounding"
    assert review.issues[0].section_key == "conclusion"
    assert "location" not in review.issues[0].model_dump()
    with pytest.raises(ValidationError):
        GroundingReviewIssue(
            issue_code="CLAIM_EVIDENCE_MISSING",
            severity="critical",
            section_key="conclusion",
            revision_instruction="x" * 501,
            message="Too long instruction.",
        )


def test_pedagogy_review_issue_uses_machine_locations() -> None:
    review = PedagogyReview(
        status="needs_revision",
        summary="Define the prerequisite before using it.",
        issues=[
            PedagogyReviewIssue(
                issue_code="PREREQUISITE_UNEXPLAINED",
                severity="warning",
                section_key="method_comparison",
                paragraph_anchor="p2",
                revision_instruction="Define the prerequisite before the example.",
                message="The example assumes an undefined concept.",
            )
        ],
    )

    assert review.review_kind == "pedagogy"
    assert review.issues[0].paragraph_anchor == "p2"
    assert "location" not in review.issues[0].model_dump()


def test_global_edit_result_embeds_full_drafts_and_claim_metadata() -> None:
    draft = NarrativeSectionDraft(
        section_key="conclusion",
        title="Conclusion",
        lead="Lead",
        paragraphs=[NarrativeParagraph(anchor="p1", text="Evidence-backed conclusion.")],
        claim_anchors=[
            NarrativeClaimAnchor(
                paragraph_anchor="p1",
                claim_id="claim-1",
                evidence_ids=["e1"],
                label="fact",
                relationship="support",
            )
        ],
    )
    result = GlobalEditResult(
        edited_section_drafts=[draft],
        change_summary="Clarified the conclusion.",
        warnings=[],
    )

    assert result.edited_section_drafts[0].claim_anchors[0].evidence_ids == ["e1"]


def test_old_snapshot_defaults_reader_metadata_to_none(old_snapshot_json: dict) -> None:
    snapshot = ReportSnapshot.model_validate(old_snapshot_json)

    assert snapshot.conclusion_status is None
    assert snapshot.reading_time_minutes is None
    assert snapshot.narrative_workflow_version is None
    assert snapshot.reader_ready is False


def test_narrative_contract_can_locate_and_type_every_report_owned_sentence() -> None:
    title_location = NarrativeSentenceLocation(field="title", sentence_index=0)
    list_location = NarrativeSentenceLocation(
        field="project_implication",
        item_index=0,
        sentence_index=0,
    )
    draft = NarrativeSectionDraft(
        section_key="conclusion",
        title="Method A is supported.",
        lead="This conclusion is bounded.",
        paragraphs=[],
        project_implications=["Use Method A for the approved scope."],
        sentence_annotations=[
            NarrativeSentence(
                location=title_location,
                text="Method A is supported.",
                kind="claim",
            ),
            NarrativeSentence(
                location=list_location,
                text="Use Method A for the approved scope.",
                kind="claim",
            ),
        ],
    )

    assert draft.sentence_annotations[0].location == title_location
    assert draft.sentence_annotations[1].location == list_location


def test_claim_anchor_supports_exact_typed_location_and_content_binding() -> None:
    location = NarrativeSentenceLocation(
        field="paragraph",
        paragraph_anchor="p1",
        sentence_index=0,
    )
    anchor = NarrativeClaimAnchor(
        location=location,
        paragraph_anchor="p1",
        sentence_index=0,
        sentence_content_hash="sha256:" + "a" * 64,
        section_draft_fingerprint="sha256:" + "b" * 64,
        claim_id="claim-1",
        evidence_ids=["e1"],
        label="fact",
        relationship="support",
    )

    assert anchor.location == location
    assert anchor.sentence_content_hash.endswith("a" * 64)
    assert anchor.section_draft_fingerprint.endswith("b" * 64)


def test_grounding_review_binds_the_exact_reviewed_draft() -> None:
    location = NarrativeSentenceLocation(
        field="paragraph",
        paragraph_anchor="p1",
        sentence_index=0,
    )
    review = GroundingReview(
        review_stage="post_edit",
        status="pass",
        summary="The exact edited draft is grounded.",
        draft_fingerprint="sha256:" + "c" * 64,
        reviewed_sentence_hashes=["sha256:" + "d" * 64],
        binding_assessments=[
            GroundingBindingAssessment(
                location=location,
                sentence_hash="sha256:" + "d" * 64,
                claim_id="claim-1",
                evidence_ids=["e1"],
                relationship="support",
                status="supported",
                rationale="The cited evidence directly supports this sentence.",
            )
        ],
    )

    assert review.draft_fingerprint.endswith("c" * 64)
    assert review.reviewed_sentence_hashes == ["sha256:" + "d" * 64]
    assert review.binding_assessments[0].location == location
    assert review.binding_assessments[0].status == "supported"


def test_grounding_binding_assessment_requires_bounded_rationale() -> None:
    with pytest.raises(ValidationError, match="rationale"):
        GroundingBindingAssessment(
            location=NarrativeSentenceLocation(field="title"),
            sentence_hash="sha256:" + "d" * 64,
            claim_id="claim-1",
            evidence_ids=["e1"],
            relationship="support",
            status="unsupported",
            rationale="",
        )


def test_decision_controlling_gap_requires_affected_claim_ids() -> None:
    with pytest.raises(ValidationError, match="affected_claim_ids"):
        CoverageGap(
            topic="runtime cost",
            reason="No benchmark",
            required_evidence=["run log"],
            controls_decision=True,
        )

    legacy = CoverageGap(topic="runtime cost", reason="No benchmark")
    assert legacy.controls_decision is None


def test_recommendation_condition_uses_typed_decision_trigger_relationship() -> None:
    recommendation = Recommendation(
        id="recommendation-a",
        scenario="Approved scope",
        recommendation="Use method A conditionally.",
        rationale="Evidence supports the bounded path.",
        evidence_ids=["e1"],
        condition_trigger_ids=["trigger-a"],
    )
    trigger = DecisionTrigger(
        id="trigger-a",
        condition="Runtime exceeds the approved budget",
        action="Use method B",
        recommendation_ids=["recommendation-a"],
        evidence_ids=["e1"],
        relationship="condition_for",
    )

    assert recommendation.condition_trigger_ids == ["trigger-a"]
    assert trigger.relationship == "condition_for"


@pytest.mark.parametrize(
    ("field", "value"),
    [("condition", ""), ("condition", "   "), ("action", ""), ("action", "\t")],
)
def test_legacy_decision_trigger_accepts_empty_or_whitespace_fields_for_reading(
    field: str,
    value: str,
) -> None:
    data = {
        "condition": "Runtime exceeds the approved budget",
        "action": "Use method B",
        field: value,
    }

    trigger = DecisionTrigger.model_validate(data)

    assert getattr(trigger, field) == value


def _generation_payload(bindings: list[dict]) -> dict:
    return {
        "section_key": "conclusion",
        "title": "Conclusion",
        "lead": "A bounded lead.",
        "paragraphs": [],
        "sentence_bindings": bindings,
    }


def test_section_generation_keeps_valid_bindings_when_one_location_is_invalid() -> None:
    generated = NarrativeSectionGeneration.model_validate(
        _generation_payload(
            [
                {"location": {"field": "lead"}, "kind": "transition", "anchors": []},
                {"location": {"field": "paragraph"}, "kind": "claim", "anchors": []},
            ]
        )
    )

    assert len(generated.sentence_bindings) == 1
    assert generated._binding_rejections == ["1:value_error"]
    assert generated.section_key == "conclusion"
    assert generated.paragraphs == []


def test_section_generation_rejects_when_every_binding_is_invalid() -> None:
    with pytest.raises(ValidationError):
        NarrativeSectionGeneration.model_validate(
            _generation_payload(
                [
                    {"location": {"field": "paragraph"}, "kind": "claim", "anchors": []},
                    {"location": {"field": "paragraph"}, "kind": "claim", "anchors": []},
                ]
            )
        )


def test_section_generation_keeps_sixteen_bindings_and_records_the_extra() -> None:
    binding = {"location": {"field": "lead"}, "kind": "transition", "anchors": []}
    generated = NarrativeSectionGeneration.model_validate(
        _generation_payload([binding] * 17)
    )

    assert len(generated.sentence_bindings) == 16
    assert generated._binding_rejections == ["16:too_many"]


def test_binding_rejections_stay_out_of_the_json_schema() -> None:
    assert "_binding_rejections" not in json.dumps(
        NarrativeSectionGeneration.model_json_schema()
    )
