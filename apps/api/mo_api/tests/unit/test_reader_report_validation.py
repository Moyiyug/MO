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
    SectionArtifactProvenance,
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
from mo_api.services.reader_report_evidence import SectionEvidencePacketBuilder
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


def _packets(
    data: dict,
    outline: ReaderReportOutline,
    artifacts,
) -> dict[str, SectionEvidencePacket]:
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
    provenance = [
        SectionArtifactProvenance(
            artifact_id=artifact.id,
            artifact_type=artifact_type,
            version=artifact.version,
            source_fingerprint=artifact.provenance.source_fingerprint,
        )
        for artifact_type, artifact in artifacts.items()
    ]
    result = {
        section_key: SectionEvidencePacket(
            task_id="t1",
            section_key=section_key,
            research_question=data["research_question"],
            scope=data["scope"],
            evidence=deepcopy(packet_evidence),
            support_relationships=deepcopy(support),
            allowed_numeric_observations=(
                [observation] if section_key == "conclusion" else []
            ),
            artifact_provenance=deepcopy(provenance),
            fingerprint="pending",
        )
        for section_key in CANONICAL_SECTION_KEYS
    }
    chapter_by_section = {
        chapter.section_key: chapter for chapter in outline.chapter_plans
    }
    for section_key, packet in result.items():
        packet.fingerprint = SectionEvidencePacketBuilder._fingerprint(
            task_id=packet.task_id,
            chapter_plan=chapter_by_section[section_key],
            research_question=packet.research_question,
            scope=packet.scope,
            evidence=packet.evidence,
            support=packet.support_relationships,
            contradiction=packet.contradiction_relationships,
            gaps=packet.gap_relationships,
            numeric=packet.allowed_numeric_observations,
            forbidden=packet.forbidden_claims,
            provenance=packet.artifact_provenance,
        )
    return result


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
        output_language="en",
    )


def _valid_inputs() -> dict:
    data = _fixture("reader_report_validation_cases.json")
    drafts = [_draft(section_key) for section_key in CANONICAL_SECTION_KEYS]
    artifacts = _artifacts()
    outline = _outline(data)
    return {
        "outline": outline,
        "packets": _packets(data, outline, artifacts),
        "drafts": drafts,
        "reviews": [
            GroundingReview(status="pass", summary="Grounded."),
            PedagogyReview(status="pass", summary="Readable."),
        ],
        "edited_drafts": deepcopy(drafts),
        "artifacts": artifacts,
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


def _refresh_packet_fingerprint(inputs: dict, section_key: str) -> None:
    packet = inputs["packets"][section_key]
    chapter = next(
        item
        for item in inputs["outline"].chapter_plans
        if item.section_key == section_key
    )
    packet.fingerprint = SectionEvidencePacketBuilder._fingerprint(
        task_id=packet.task_id,
        chapter_plan=chapter,
        research_question=packet.research_question,
        scope=packet.scope,
        evidence=packet.evidence,
        support=packet.support_relationships,
        contradiction=packet.contradiction_relationships,
        gaps=packet.gap_relationships,
        numeric=packet.allowed_numeric_observations,
        forbidden=packet.forbidden_claims,
        provenance=packet.artifact_provenance,
    )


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
    _refresh_packet_fingerprint(inputs, "conclusion")

    assert _blocking_codes(inputs) == {"NARRATIVE_CLAIM_ANCHOR_INVALID"}


def test_unanchored_factual_paragraph_is_blocking() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        draft = next(
            item
            for item in inputs[stage]
            if item.section_key == "research_landscape"
        )
        draft.paragraphs[0].text = "Method A supports the approved scope."
        draft.claim_anchors = []

    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in _blocking_codes(inputs)


def test_unanchored_factual_list_item_is_blocking_but_explicit_teaching_is_safe() -> None:
    factual = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        draft = next(
            item
            for item in factual[stage]
            if item.section_key == "research_landscape"
        )
        draft.project_implications = ["Method A outperforms method B."]
    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in _blocking_codes(factual)

    teaching = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        draft = next(
            item
            for item in teaching[stage]
            if item.section_key == "research_landscape"
        )
        draft.paragraphs[0].text = (
            "Consider how the mechanism changes under a different assumption."
        )
        draft.claim_anchors = []
    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" not in _blocking_codes(teaching)


def test_title_and_structural_lead_do_not_hide_embedded_factual_claims() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        draft = next(
            item
            for item in inputs[stage]
            if item.section_key == "research_landscape"
        )
        draft.title = "Method A is best"
        draft.lead = "This section explains that method A outperforms method B."

    fields = {
        issue.field
        for issue in ReaderReportValidator().validate(**inputs)
        if issue.code == "NARRATIVE_CLAIM_ANCHOR_INVALID"
    }
    assert "research_landscape.title.sentence.0" in fields
    assert "research_landscape.lead.sentence.0" in fields


def test_runtime_sentence_requires_a_same_sentence_current_task_run_log() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        draft = inputs[stage][0]
        draft.paragraphs[0].text = (
            "The repository documents a prior benchmark. "
            "We ran the local benchmark."
        )
        draft.claim_anchors = [
            NarrativeClaimAnchor(
                paragraph_anchor="p-conclusion",
                sentence_index=0,
                claim_id="source-e1",
                evidence_ids=["e1"],
                label=ClaimLabel.FACT,
                relationship=NarrativeSupportRelationship.SUPPORT,
            ),
            NarrativeClaimAnchor(
                paragraph_anchor="p-conclusion",
                sentence_index=1,
                claim_id="source-run1",
                evidence_ids=["run1"],
                label=ClaimLabel.FACT,
                relationship=NarrativeSupportRelationship.SUPPORT,
            ),
        ]

    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" not in _blocking_codes(inputs)

    for stage in ("drafts", "edited_drafts"):
        anchors = inputs[stage][0].claim_anchors
        anchors[0].sentence_index = 1
        anchors[1].sentence_index = 0
    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" in _blocking_codes(inputs)

    for stage in ("drafts", "edited_drafts"):
        anchor = inputs[stage][0].claim_anchors[0]
        anchor.sentence_index = 0
        inputs[stage][0].claim_anchors = [anchor]
    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" in _blocking_codes(inputs)


def test_runtime_policy_covers_lists_and_distinguishes_attribution_and_proposals() -> None:
    runtime_list = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        runtime_list[stage][0].limitations = ["We ran the local benchmark."]
    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" in _blocking_codes(runtime_list)

    attributed = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        attributed[stage][0].paragraphs[0].text = (
            "The repository documents a prior benchmark run."
        )
    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" not in _blocking_codes(attributed)

    proposed = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        experiment = next(
            item
            for item in proposed[stage]
            if item.section_key == "experiment_plan"
        )
        experiment.paragraphs[0].text = (
            "The approved experiment will run after user approval."
        )
    assert "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED" not in _blocking_codes(
        proposed
    )


def test_self_runtime_language_takes_precedence_over_source_attribution() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        inputs[stage][0].paragraphs[0].text = (
            "The paper reported that we ran the local benchmark."
        )

    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" in _blocking_codes(inputs)


def test_grounding_change_without_post_edit_resolution_proof_stays_blocking() -> None:
    inputs = _valid_inputs()
    critical = GroundingReviewIssue(
        issue_code="UNSUPPORTED_SENTENCE",
        issue_fingerprint="grounding-critical-1",
        severity=ReviewSeverity.CRITICAL,
        section_key="conclusion",
        paragraph_anchor="p-conclusion",
        claim_id="source-e1",
        revision_instruction="Remove the unsupported wording.",
        message="The paragraph overstates the evidence.",
        evidence_ids=["e1"],
    )
    inputs["reviews"] = [
        GroundingReview(
            review_stage="pre_edit",
            status="needs_revision",
            summary="Critical issue.",
            issues=[critical],
        )
    ]
    inputs["edited_drafts"][0].paragraphs[0].text = (
        "The wording changed, but no reviewer proved resolution."
    )

    assert "GROUNDING_CRITICAL_UNRESOLVED" in _blocking_codes(inputs)


def test_post_edit_grounding_fingerprint_is_explicit_resolution_proof() -> None:
    inputs = _valid_inputs()
    critical = GroundingReviewIssue(
        issue_code="UNSUPPORTED_SENTENCE",
        issue_fingerprint="grounding-critical-1",
        severity=ReviewSeverity.CRITICAL,
        section_key="conclusion",
        paragraph_anchor="p-conclusion",
        claim_id="source-e1",
        revision_instruction="Remove the unsupported wording.",
        message="The paragraph overstates the evidence.",
        evidence_ids=["e1"],
    )
    inputs["reviews"] = [
        GroundingReview(
            review_stage="pre_edit",
            status="needs_revision",
            summary="Critical issue.",
            issues=[critical],
        ),
        GroundingReview(
            review_stage="post_edit",
            status="pass",
            summary="Critical issue resolved.",
            resolved_issue_fingerprints=["grounding-critical-1"],
        ),
    ]

    assert "GROUNDING_CRITICAL_UNRESOLVED" not in _blocking_codes(inputs)


def test_gap_word_overlap_does_not_control_a_decision_without_typed_link() -> None:
    inputs = _valid_inputs()
    inputs["artifacts"][ArtifactType.EVIDENCE_MAP].payload.coverage_gaps.append(
        CoverageGap(
            topic="approved scope evidence",
            reason="A related source is absent.",
            required_evidence=["another source"],
            controls_decision=False,
            affected_claim_ids=["source-e1"],
        )
    )

    assert "CONCLUSION_STATUS_MISMATCH" not in _blocking_codes(inputs)


def test_numeric_observation_requires_current_packet_evidence_and_full_context() -> None:
    wrong_evidence = _valid_inputs()
    wrong_evidence["packets"]["conclusion"].allowed_numeric_observations[0].evidence_ids = [
        "missing"
    ]
    _refresh_packet_fingerprint(wrong_evidence, "conclusion")
    wrong_evidence["edited_drafts"][0].paragraphs[0].text = (
        "The benchmark accuracy was 42% on dataset-a-v1."
    )
    assert "NUMERIC_SOURCE_CONTEXT_MISSING" in _blocking_codes(wrong_evidence)

    partial_context = _valid_inputs()
    partial_context["edited_drafts"][0].paragraphs[0].text = (
        "The benchmark result was 42%."
    )
    assert "NUMERIC_SOURCE_CONTEXT_MISSING" in _blocking_codes(partial_context)


@pytest.mark.parametrize(
    ("value", "unit", "context", "sample", "text"),
    [
        (
            "1.2e-3",
            "s",
            "error rate",
            "dataset-a-v1",
            "The error rate was 1.2e-3 s for dataset-a-v1.",
        ),
        (
            "2024",
            "year",
            "publication year",
            "paper-a",
            "The publication year 2024 is recorded for paper-a.",
        ),
        (
            "v1.2.3",
            "version",
            "release version",
            "repo-a",
            "The release version v1.2.3 is recorded for repo-a.",
        ),
        (
            "1,000",
            "samples",
            "sample size",
            "dataset-a-v1",
            "The sample size was 1,000 samples for dataset-a-v1.",
        ),
    ],
)
def test_allowed_numeric_formats_are_exactly_grounded(
    value: str,
    unit: str,
    context: str,
    sample: str,
    text: str,
) -> None:
    inputs = _valid_inputs()
    packet = inputs["packets"]["conclusion"]
    packet.allowed_numeric_observations = [
        AllowedNumericObservation(
            value=value,
            unit=unit,
            context=context,
            sample_or_version=sample,
            evidence_ids=["e1"],
        )
    ]
    _refresh_packet_fingerprint(inputs, "conclusion")
    inputs["edited_drafts"][0].paragraphs[0].text = text

    assert "NUMERIC_SOURCE_CONTEXT_MISSING" not in _blocking_codes(inputs)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value["packets"].__setitem__(
            "wrong_mapping_key",
            value["packets"].pop("conclusion"),
        ),
        lambda value: setattr(
            value["packets"]["conclusion"],
            "fingerprint",
            "sha256:stale",
        ),
        lambda value: setattr(
            value["packets"]["conclusion"].artifact_provenance[0],
            "source_fingerprint",
            "sha256:stale",
        ),
    ],
)
def test_packet_set_mapping_fingerprint_and_provenance_are_integral(
    mutation,
) -> None:
    inputs = _valid_inputs()
    mutation(inputs)

    assert "NARRATIVE_GENERATION_INCOMPLETE" in _blocking_codes(inputs)


def test_anchor_requires_review_flag_must_match_the_artifact_claim() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        draft = next(
            item
            for item in inputs[stage]
            if item.section_key == "research_landscape"
        )
        draft.claim_anchors[0].requires_user_review = True

    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in _blocking_codes(inputs)


def test_pending_anchor_requires_a_typed_gap_or_forbidden_relationship() -> None:
    inputs = _valid_inputs()
    inputs["artifacts"][ArtifactType.EVIDENCE_MAP].claims.append(
        ReportClaim(
            id="pending-landscape",
            claim="The landscape evidence is incomplete.",
            label=ClaimLabel.PENDING,
        )
    )
    for stage in ("drafts", "edited_drafts"):
        draft = next(
            item
            for item in inputs[stage]
            if item.section_key == "research_landscape"
        )
        draft.claim_anchors = [
            NarrativeClaimAnchor(
                paragraph_anchor="p-research_landscape",
                claim_id="pending-landscape",
                label=ClaimLabel.PENDING,
                relationship=NarrativeSupportRelationship.GAP,
            )
        ]

    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in _blocking_codes(inputs)


def test_output_language_is_typed_and_matches_outline_and_snapshot() -> None:
    invalid = _valid_inputs()
    invalid["output_language"] = "fr"
    with pytest.raises(ValueError):
        ReaderReportValidator().validate(**invalid)

    outline_mismatch = _valid_inputs()
    outline_mismatch["outline"].language = "zh"
    assert "REPORT_LANGUAGE_MISMATCH" in _blocking_codes(outline_mismatch)

    snapshot_mismatch = _valid_inputs()
    snapshot = _snapshot(
        snapshot_mismatch["artifacts"],
        ReportConclusionStatus.SUPPORTED,
    )
    snapshot.output_language = "zh"
    assert "REPORT_LANGUAGE_MISMATCH" in _blocking_codes(
        snapshot_mismatch,
        snapshot=snapshot,
    )

    missing_snapshot_language = _valid_inputs()
    snapshot = _snapshot(
        missing_snapshot_language["artifacts"],
        ReportConclusionStatus.SUPPORTED,
    )
    snapshot.output_language = None
    assert "REPORT_LANGUAGE_MISMATCH" in _blocking_codes(
        missing_snapshot_language,
        snapshot=snapshot,
    )


def test_public_internal_field_discussion_is_not_treated_as_a_leak() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        inputs[stage][0].paragraphs[0].text = (
            "The public API documents the claim_id field for interoperability."
        )

    assert "INTERNAL_ID_LEAKED" not in _blocking_codes(inputs)


def test_issue_deduplication_preserves_distinct_report_fields() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        draft = next(
            item
            for item in inputs[stage]
            if item.section_key == "research_landscape"
        )
        draft.lead = "Method A supports the approved scope."
        draft.project_implications = ["Method A outperforms method B."]

    issues = ReaderReportValidator().validate(**inputs)
    fields = {
        issue.field
        for issue in issues
        if issue.code == "NARRATIVE_CLAIM_ANCHOR_INVALID"
    }
    assert {
        "research_landscape.lead.sentence.0",
        "research_landscape.project_implications.0.sentence.0",
    } <= fields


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
    inputs["packets"]["conclusion"].gap_relationships.append(
        SectionEvidenceRelationship(
            relationship=NarrativeSupportRelationship.GAP,
            topic="method A decision",
            claim_id="pending-conclusion",
            required_evidence=["controlled comparison"],
        )
    )
    _refresh_packet_fingerprint(inputs, "conclusion")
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
