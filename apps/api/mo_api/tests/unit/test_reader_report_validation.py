from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

import pytest

from mo_api.models.enums import ClaimLabel
from mo_api.models.evidence import ReportClaim
from mo_api.models.reader_report import (
    AllowedNumericObservation,
    GroundingReview,
    GroundingReviewIssue,
    NarrativeClaimAnchor,
    NarrativeParagraph,
    NarrativeSectionDraft,
    NarrativeSupportRelationship,
    PedagogyReview,
    ReaderReportChapterPlan,
    ReaderReportOutline,
    ReviewSeverity,
    SectionEvidenceItem,
    SectionEvidencePacket,
    SectionEvidenceRelationship,
)
from mo_api.models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    ArtifactReference,
    ReportConclusionStatus,
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from mo_api.models.research_artifact import ArtifactType, CoverageGap
from mo_api.services.reader_report_validation import (
    PEDAGOGY_CRITICAL_REGENERATION_THRESHOLD,
    PEDAGOGY_REPEATED_REGENERATION_THRESHOLD,
    ReaderReportValidator,
)
from mo_api.services.research_quality import ReportQualityGate

from .test_artifact_validation import _artifacts, _context


FIXTURE_ROOT = (
    Path(__file__).parents[1] / "fixtures" / "research_quality"
)
NOW = datetime.now(timezone.utc)


def _fixture(name: str) -> dict:
    return json.loads(
        (FIXTURE_ROOT / name).read_text(encoding="utf-8")
    )


def _outline(data: dict) -> ReaderReportOutline:
    chapters = [
        ReaderReportChapterPlan(
            section_key=section_key,
            purpose=f"Explain the role of {section_key}.",
            questions=[f"How does {section_key} affect the decision?"],
            concepts=["mechanism", "tradeoff", "uncertainty"],
            allowed_artifact_types=list(ArtifactType),
            required_claim_ids=["source-e1"],
            required_evidence_topics=["method A"],
            planned_examples=[f"A scoped {section_key} example"],
            previous_connection=None,
            next_connection=None,
            forbidden_overclaims=["Do not claim an unobserved run."],
            required_ideas=["mechanism", "tradeoff", "uncertainty"],
        )
        for section_key in CANONICAL_SECTION_KEYS
    ]
    return ReaderReportOutline(
        title="Evaluating method A",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["Explain the mechanism and decision limits."],
        prerequisite_concepts=["controlled comparison"],
        core_terms=["mechanism", "evidence", "uncertainty"],
        central_question=data["research_question"],
        argument_thesis="Method A should be judged from scoped evidence.",
        chapter_plans=chapters,
        common_misconceptions=["Static evidence is not a completed experiment."],
        expected_conclusion_status=data["expected_conclusion_status"],
        evidence_gap_summary=[],
        language=data["output_language"],
    )


def _packets(data: dict) -> dict[str, SectionEvidencePacket]:
    context = _context()
    packet_evidence = [
        SectionEvidenceItem(
            evidence_id=item.id,
            reader_ref=f"S{index}",
            source_type=item.source_type,
            source_uri=item.source_uri,
            locator=item.locator,
            quote_or_summary=item.quote_or_summary,
        )
        for index, item in enumerate(context.evidence_items, start=1)
    ]
    support = [
        SectionEvidenceRelationship(
            relationship=NarrativeSupportRelationship.SUPPORT,
            topic="method A",
            claim_id="source-e1",
            evidence_ids=["e1"],
        ),
        SectionEvidenceRelationship(
            relationship=NarrativeSupportRelationship.SUPPORT,
            topic="runtime observation",
            claim_id="source-run1",
            evidence_ids=["run1"],
        ),
    ]
    observation = AllowedNumericObservation.model_validate(
        data["allowed_numeric_observation"]
    )
    return {
        section_key: SectionEvidencePacket(
            task_id="t1",
            section_key=section_key,
            research_question=data["research_question"],
            scope=data["scope"],
            evidence=packet_evidence,
            support_relationships=deepcopy(support),
            allowed_numeric_observations=(
                [observation] if section_key == "conclusion" else []
            ),
            fingerprint=f"sha256:{section_key}",
        )
        for section_key in CANONICAL_SECTION_KEYS
    }


def _draft(section_key: str) -> NarrativeSectionDraft:
    paragraph_anchor = f"p-{section_key}"
    return NarrativeSectionDraft(
        section_key=section_key,
        title=section_key.replace("_", " ").title(),
        lead=f"This section explains {section_key.replace('_', ' ')}.",
        paragraphs=[
            NarrativeParagraph(
                anchor=paragraph_anchor,
                text=(
                    "The available evidence supports the scoped explanation "
                    "without claiming an unobserved execution."
                ),
            )
        ],
        teaching_examples=["Compare the documented mechanism with the decision need."],
        misconception_corrections=["Static documentation is not a completed run."],
        project_implications=["Use the evidence boundary when deciding the next check."],
        claim_anchors=[
            NarrativeClaimAnchor(
                paragraph_anchor=paragraph_anchor,
                claim_id="source-e1",
                evidence_ids=["e1"],
                label=ClaimLabel.FACT,
                relationship=NarrativeSupportRelationship.SUPPORT,
            )
        ],
        limitations=["The conclusion remains limited to the approved scope."],
        follow_up_questions=["Which controlled check would reduce uncertainty?"],
    )


def _snapshot(artifacts, status: ReportConclusionStatus) -> ReportSnapshot:
    return ReportSnapshot(
        id="snapshot-reader",
        task_id="t1",
        version=1,
        report_template="method_selection",
        artifact_references=[
            ArtifactReference(
                artifact_type=artifact_type,
                artifact_id=artifact.id,
                version=artifact.version,
            )
            for artifact_type, artifact in artifacts.items()
        ],
        sections=[],
        markdown="",
        status=ReportSnapshotStatus.DRAFT,
        provenance=ReportSnapshotProvenance(
            renderer_name="reader-report",
            renderer_version="1",
            source_fingerprint="sha256:reader",
        ),
        created_at=NOW,
        conclusion_status=status,
    )


def _valid_inputs() -> dict:
    data = _fixture("reader_report_validation_cases.json")
    drafts = [_draft(section_key) for section_key in CANONICAL_SECTION_KEYS]
    return {
        "outline": _outline(data),
        "packets": _packets(data),
        "drafts": drafts,
        "reviews": [
            GroundingReview(status="pass", summary="Grounded."),
            PedagogyReview(status="pass", summary="Readable."),
        ],
        "edited_drafts": deepcopy(drafts),
        "artifacts": _artifacts(),
        "evidence_items": _context().evidence_items,
        "output_language": data["output_language"],
    }


def _blocking_codes(inputs: dict, *, snapshot=None) -> set[str]:
    return {
        issue.code
        for issue in ReaderReportValidator().validate(
            **inputs,
            snapshot=snapshot,
        )
        if issue.blocking
    }


def test_valid_reader_report_has_no_validation_issues() -> None:
    inputs = _valid_inputs()
    assert ReaderReportValidator().validate(
        **inputs,
        snapshot=_snapshot(
            inputs["artifacts"],
            ReportConclusionStatus.SUPPORTED,
        ),
    ) == []


def test_generic_term_overlap_does_not_hide_research_object_mismatch() -> None:
    inputs = _valid_inputs()
    inputs["outline"].central_question = (
        "How should method B be evaluated for the approved scope?"
    )

    assert _blocking_codes(inputs) == {"RESEARCH_OBJECT_MISMATCH"}


def test_claim_anchor_rejects_stale_packet_evidence_projection() -> None:
    inputs = _valid_inputs()
    inputs["packets"]["conclusion"].evidence[0].source_uri = "repo://stale"

    assert _blocking_codes(inputs) == {"NARRATIVE_CLAIM_ANCHOR_INVALID"}


@pytest.mark.parametrize(
    ("expected_code", "mutate"),
    [
        (
            "RESEARCH_OBJECT_MISMATCH",
            lambda value: setattr(
                value["outline"],
                "central_question",
                "How does an unrelated widget behave?",
            ),
        ),
        (
            "NARRATIVE_SECTION_MISSING",
            lambda value: (
                value.__setitem__(
                    "drafts",
                    [
                        item
                        for item in value["drafts"]
                        if item.section_key != "decision_path"
                    ],
                ),
                value.__setitem__(
                    "edited_drafts",
                    [
                        item
                        for item in value["edited_drafts"]
                        if item.section_key != "decision_path"
                    ],
                ),
            ),
        ),
        (
            "NARRATIVE_CLAIM_ANCHOR_INVALID",
            lambda value: setattr(
                value["edited_drafts"][0].claim_anchors[0],
                "claim_id",
                "missing-claim",
            ),
        ),
        (
            "NUMERIC_SOURCE_CONTEXT_MISSING",
            lambda value: setattr(
                value["edited_drafts"][0].paragraphs[0],
                "text",
                "The benchmark reached 99% accuracy.",
            ),
        ),
        (
            "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME",
            lambda value: setattr(
                value["edited_drafts"][0].paragraphs[0],
                "text",
                "We ran the benchmark and observed stable behavior.",
            ),
        ),
        (
            "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED",
            lambda value: setattr(
                next(
                    item
                    for item in value["edited_drafts"]
                    if item.section_key == "experiment_plan"
                ).paragraphs[0],
                "text",
                "The proposed experiment was completed and the result showed improvement.",
            ),
        ),
        (
            "CONCLUSION_STATUS_MISMATCH",
            lambda value: setattr(
                value["outline"],
                "expected_conclusion_status",
                ReportConclusionStatus.INSUFFICIENT,
            ),
        ),
        (
            "INTERNAL_ID_LEAKED",
            lambda value: setattr(
                value["edited_drafts"][0].paragraphs[0],
                "text",
                "The internal field claim_id=source-e1 identifies the conclusion.",
            ),
        ),
        (
            "REPORT_LANGUAGE_MISMATCH",
            lambda value: setattr(
                value["edited_drafts"][0].paragraphs[0],
                "text",
                "这一段错误地漂移到了中文，且属于报告自有叙述。",
            ),
        ),
        (
            "GROUNDING_CRITICAL_UNRESOLVED",
            lambda value: value.__setitem__(
                "reviews",
                [
                    GroundingReview(
                        status="needs_revision",
                        summary="A critical issue remains.",
                        issues=[
                            GroundingReviewIssue(
                                issue_code="UNSUPPORTED_SENTENCE",
                                severity=ReviewSeverity.CRITICAL,
                                section_key="conclusion",
                                paragraph_anchor="p-conclusion",
                                claim_id="source-e1",
                                revision_instruction="Remove the unsupported wording.",
                                message="The paragraph overstates the evidence.",
                                evidence_ids=["e1"],
                            )
                        ],
                    ),
                    PedagogyReview(status="pass", summary="Readable."),
                ],
            ),
        ),
        (
            "NARRATIVE_GENERATION_INCOMPLETE",
            lambda value: (
                setattr(value["drafts"][3], "lead", ""),
                setattr(value["drafts"][3], "paragraphs", []),
                setattr(value["drafts"][3], "claim_anchors", []),
                setattr(value["edited_drafts"][3], "lead", ""),
                setattr(value["edited_drafts"][3], "paragraphs", []),
                setattr(value["edited_drafts"][3], "claim_anchors", []),
            ),
        ),
        (
            "EDITOR_UNAPPROVED_CLAIM",
            lambda value: value["edited_drafts"][0].claim_anchors.append(
                NarrativeClaimAnchor(
                    paragraph_anchor="p-conclusion",
                    claim_id="source-run1",
                    evidence_ids=["run1"],
                    label=ClaimLabel.FACT,
                    relationship=NarrativeSupportRelationship.SUPPORT,
                )
            ),
        ),
    ],
)
def test_each_reader_report_blocker_has_an_exact_issue_code(
    expected_code: str,
    mutate,
) -> None:
    assert expected_code in _fixture(
        "reader_report_validation_cases.json"
    )["blocking_codes"]
    inputs = _valid_inputs()
    mutate(inputs)

    assert _blocking_codes(inputs) == {expected_code}


def test_allowed_number_requires_value_unit_context_and_packet_provenance() -> None:
    inputs = _valid_inputs()
    inputs["edited_drafts"][0].paragraphs[0].text = (
        "The benchmark accuracy was 42% on dataset-a-v1."
    )

    assert "NUMERIC_SOURCE_CONTEXT_MISSING" not in _blocking_codes(inputs)


def test_pedagogy_issues_are_non_blocking_and_targeted_by_threshold() -> None:
    fixture = _fixture("reader_report_pedagogy.json")
    review = PedagogyReview(
        status="needs_revision",
        summary="Targeted teaching revisions are needed.",
        issues=fixture["issues"],
    )
    drafts = _valid_inputs()["drafts"]

    issues = ReaderReportValidator().validate_pedagogy(review, drafts)

    assert PEDAGOGY_CRITICAL_REGENERATION_THRESHOLD == 1
    assert PEDAGOGY_REPEATED_REGENERATION_THRESHOLD == 2
    assert {issue.code for issue in issues} == {
        "CORE_TERM_UNEXPLAINED",
        "MECHANISM_EXPLANATION_SHALLOW",
        "REPEATED_BOILERPLATE",
        "TRANSITION_WEAK",
        "EXAMPLE_NOT_CLARIFYING",
        "AUDIENCE_LEVEL_MISMATCH",
        "LIST_LIKE_PROSE_EXCESSIVE",
    }
    assert all(not issue.blocking for issue in issues)
    assert {
        issue.code
        for issue in issues
        if issue.field and issue.field.endswith(".targeted_regeneration")
    } == {"CORE_TERM_UNEXPLAINED", "REPEATED_BOILERPLATE"}


def test_a_low_severity_pedagogy_model_issue_never_blocks() -> None:
    low_severity_issue = _fixture("reader_report_pedagogy.json")["issues"][1]
    low_severity_issue["severity"] = "info"
    review = PedagogyReview(
        status="needs_revision",
        summary="One low-severity issue.",
        issues=[low_severity_issue],
    )

    issues = ReaderReportValidator().validate_pedagogy(
        review,
        _valid_inputs()["drafts"],
    )

    assert all(not issue.blocking for issue in issues)


def test_insufficient_conclusion_is_confirmable() -> None:
    fixture = _fixture("reader_report_insufficient.json")
    inputs = _valid_inputs()
    inputs["outline"].expected_conclusion_status = (
        ReportConclusionStatus.INSUFFICIENT
    )
    artifacts = inputs["artifacts"]
    artifacts[ArtifactType.EVIDENCE_MAP].payload.coverage_gaps.append(
        CoverageGap.model_validate(fixture["gap"])
    )
    artifacts[ArtifactType.EVIDENCE_MAP].claims.append(
        ReportClaim(
            id="pending-conclusion",
            claim=fixture["conclusion_text"],
            label=ClaimLabel.PENDING,
        )
    )
    for drafts_key in ("drafts", "edited_drafts"):
        conclusion = inputs[drafts_key][0]
        conclusion.paragraphs[0].text = fixture["conclusion_text"]
        conclusion.claim_anchors = [
            NarrativeClaimAnchor(
                paragraph_anchor="p-conclusion",
                claim_id="pending-conclusion",
                label=ClaimLabel.PENDING,
                relationship=NarrativeSupportRelationship.GAP,
            )
        ]
    snapshot = _snapshot(artifacts, ReportConclusionStatus.INSUFFICIENT)
    reader_issues = ReaderReportValidator().validate(
        **inputs,
        snapshot=snapshot,
    )

    evaluation = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1",
        snapshot_id=snapshot.id,
        artifacts=artifacts,
        evidence_items=inputs["evidence_items"],
        snapshot=snapshot,
        reader_validation_issues=reader_issues,
    )

    assert "CONCLUSION_STATUS_MISMATCH" not in evaluation.blocking_issue_codes
    assert not evaluation.is_blocked
