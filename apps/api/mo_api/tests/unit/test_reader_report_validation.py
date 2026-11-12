from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

import pytest

from mo_api.models.enums import ClaimLabel
from mo_api.models.evidence import ReportClaim
from mo_api.models.reader_report import (
    ForbiddenClaim,
    GroundingBindingAssessment,
    GroundingReview,
    GroundingReviewIssue,
    NarrativeClaimAnchor,
    NarrativeParagraph,
    NarrativeSentence,
    NarrativeSentenceField,
    NarrativeSentenceKind,
    NarrativeSectionDraft,
    NarrativeSupportRelationship,
    PedagogyReview,
    ReaderReportChapterPlan,
    ReaderReportOutline,
    ReviewSeverity,
    SectionArtifactProvenance,
    SectionEvidenceItem,
    SectionEvidencePacket,
)
from mo_api.models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    ArtifactReference,
    ReportConclusionStatus,
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from mo_api.models.research_artifact import (
    ArtifactType,
    CoverageGap,
    DecisionTrigger,
)
from mo_api.services.reader_report_evidence import SectionEvidencePacketBuilder
from mo_api.services.reader_report_validation import (
    _semantic_source_covered,
    PEDAGOGY_CRITICAL_REGENERATION_THRESHOLD,
    PEDAGOGY_REPEATED_REGENERATION_THRESHOLD,
    ReaderReportValidator,
    canonical_grounding_issue_fingerprint,
    iter_narrative_sentences,
    narrative_report_fingerprint,
    narrative_section_fingerprint,
    narrative_sentence_hash,
    split_narrative_sentences,
)
from mo_api.services.research_quality import ReportQualityGate

from .test_artifact_validation import _artifacts, _context


pytestmark = pytest.mark.pure_unit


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
            required_claim_ids=["source-e1", "source-run1"],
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
    evidence_items,
) -> dict[str, SectionEvidencePacket]:
    builder = SectionEvidencePacketBuilder()
    return {
        chapter.section_key: builder.build(
            task_id="t1",
            chapter_plan=chapter,
            research_question=data["research_question"],
            scope=data["scope"],
            artifacts=artifacts,
            evidence_items=evidence_items,
        )
        for chapter in outline.chapter_plans
    }


def _draft(section_key: str) -> NarrativeSectionDraft:
    paragraph_anchor = f"p-{section_key}"
    draft = NarrativeSectionDraft(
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
        claim_anchors=[],
        limitations=["The conclusion remains limited to the approved scope."],
        follow_up_questions=["Which controlled check would reduce uncertainty?"],
    )
    kind_by_field = {
        "title": "transition",
        "lead": "teaching",
        "paragraph": "claim",
        "teaching_example": "teaching",
        "misconception_correction": "teaching",
        "project_implication": "teaching",
        "limitation": "limitation",
        "follow_up_question": "question",
    }
    draft.sentence_annotations = [
        NarrativeSentence(
            location=location,
            text=text,
            kind=kind_by_field[location.field.value],
        )
        for location, text in iter_narrative_sentences(draft)
    ]
    draft.claim_anchors = [
        NarrativeClaimAnchor(
            location=annotation.location,
            paragraph_anchor=annotation.location.paragraph_anchor,
            sentence_index=annotation.location.sentence_index,
            claim_id="source-e1",
            evidence_ids=["e1"],
            label=ClaimLabel.FACT,
            relationship=NarrativeSupportRelationship.SUPPORT,
        )
        for annotation in draft.sentence_annotations
    ]
    _rebind_section(draft)
    return draft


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


def _supported_binding_assessments(
    drafts: list[NarrativeSectionDraft],
) -> list[GroundingBindingAssessment]:
    return [
        GroundingBindingAssessment(
            location=anchor.location,
            sentence_hash=anchor.sentence_content_hash,
            claim_id=anchor.claim_id,
            evidence_ids=anchor.evidence_ids,
            relationship=anchor.relationship,
            status="supported",
            rationale="The exact sentence is supported by the bound evidence.",
        )
        for draft in drafts
        for anchor in draft.claim_anchors
    ]


def _valid_inputs() -> dict:
    artifacts = _artifacts()
    source_claim = next(
        claim
        for artifact in artifacts.values()
        for claim in artifact.claims
        if claim.id == "source-e1"
    )
    source_claim.claim = " ".join(
        [
            source_claim.claim,
            "The benchmark reached 99% accuracy.",
            "We ran the benchmark and observed stable behavior.",
            (
                "The proposed experiment was completed and the result "
                "showed improvement."
            ),
            (
                "The internal field claim_id=source-e1 identifies the "
                "conclusion."
            ),
            "这一段错误地漂移到了中文，且属于报告自有叙述。",
        ]
    )
    brief = artifacts[ArtifactType.RESEARCH_BRIEF].payload
    data = _fixture("reader_report_validation_cases.json")
    data["research_question"] = brief.research_question
    data["scope"] = brief.scope
    drafts = [_draft(section_key) for section_key in CANONICAL_SECTION_KEYS]
    outline = _outline(data)
    edited_drafts = deepcopy(drafts)
    evidence_items = _context().evidence_items
    trusted_reader_vocabulary = " ".join(
        annotation.text
        for draft in drafts
        for annotation in draft.sentence_annotations
    )
    evidence_items[0].quote_or_summary = (
        f"{evidence_items[0].quote_or_summary}. {trusted_reader_vocabulary}"
    )
    edited_fingerprint = narrative_report_fingerprint(edited_drafts)
    return {
        "outline": outline,
        "packets": _packets(data, outline, artifacts, evidence_items),
        "drafts": drafts,
        "reviews": [
            GroundingReview(
                review_stage="post_edit",
                status="pass",
                summary="Grounded.",
                draft_fingerprint=edited_fingerprint,
                reviewed_sentence_hashes=[
                    narrative_sentence_hash(annotation.text)
                    for draft in edited_drafts
                    for annotation in draft.sentence_annotations
                ],
                binding_assessments=_supported_binding_assessments(
                    edited_drafts
                ),
            ),
            PedagogyReview(status="pass", summary="Readable."),
        ],
        "edited_drafts": edited_drafts,
        "artifacts": artifacts,
        "evidence_items": evidence_items,
        "output_language": data["output_language"],
    }


def _rebind_section(draft: NarrativeSectionDraft) -> None:
    sentence_by_location = {
        annotation.location.model_dump_json(): annotation.text
        for annotation in draft.sentence_annotations
    }
    section_fingerprint = narrative_section_fingerprint(draft)
    for anchor in draft.claim_anchors:
        if anchor.location is None:
            continue
        anchor.sentence_content_hash = narrative_sentence_hash(
            sentence_by_location[anchor.location.model_dump_json()]
        )
        anchor.section_draft_fingerprint = section_fingerprint


def _sync_section_sentences(
    draft: NarrativeSectionDraft,
    *,
    kind_overrides: dict[str, NarrativeSentenceKind] | None = None,
) -> None:
    existing_kinds = {
        annotation.location.model_dump_json(): annotation.kind
        for annotation in draft.sentence_annotations
    }
    default_kinds = {
        "title": NarrativeSentenceKind.TRANSITION,
        "lead": NarrativeSentenceKind.TEACHING,
        "paragraph": NarrativeSentenceKind.CLAIM,
        "teaching_example": NarrativeSentenceKind.TEACHING,
        "misconception_correction": NarrativeSentenceKind.TEACHING,
        "project_implication": NarrativeSentenceKind.TEACHING,
        "limitation": NarrativeSentenceKind.LIMITATION,
        "follow_up_question": NarrativeSentenceKind.QUESTION,
    }
    overrides = kind_overrides or {}
    draft.sentence_annotations = [
        NarrativeSentence(
            location=location,
            text=text,
            kind=overrides.get(
                location.model_dump_json(),
                existing_kinds.get(
                    location.model_dump_json(),
                    default_kinds[location.field.value],
                ),
            ),
        )
        for location, text in iter_narrative_sentences(draft)
    ]
    _rebind_section(draft)


def _refresh_post_edit_grounding(inputs: dict, *, status: str = "pass") -> None:
    edited_drafts = inputs["edited_drafts"]
    inputs["reviews"] = [
        review
        for review in inputs["reviews"]
        if not isinstance(review, GroundingReview)
    ]
    inputs["reviews"].insert(
        0,
        GroundingReview(
            review_stage="post_edit",
            status=status,
            summary="Reviewed the exact edited draft.",
            draft_fingerprint=narrative_report_fingerprint(edited_drafts),
            reviewed_sentence_hashes=[
                narrative_sentence_hash(annotation.text)
                for draft in edited_drafts
                for annotation in draft.sentence_annotations
            ],
            binding_assessments=_supported_binding_assessments(
                edited_drafts
            ),
        ),
    )


def _replace_conclusion_paragraph(inputs: dict, text: str) -> None:
    for stage in ("drafts", "edited_drafts"):
        section = next(
            item
            for item in inputs[stage]
            if item.section_key == "conclusion"
        )
        section.paragraphs[0].text = text
        _sync_section_sentences(section)
    _refresh_post_edit_grounding(inputs)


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


def _rebuild_packets(inputs: dict) -> None:
    brief = inputs["artifacts"][ArtifactType.RESEARCH_BRIEF].payload
    inputs["packets"] = {
        chapter.section_key: SectionEvidencePacketBuilder().build(
            task_id="t1",
            chapter_plan=chapter,
            research_question=brief.research_question,
            scope=brief.scope,
            artifacts=inputs["artifacts"],
            evidence_items=inputs["evidence_items"],
        )
        for chapter in inputs["outline"].chapter_plans
    }


def test_failure_replay_manifest_points_at_this_validator() -> None:
    manifest_path = (
        Path(__file__).parents[1]
        / "fixtures"
        / "reader_report_live_regressions"
        / "manifest.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    stale = [
        case["pytest_node_id"]
        for case in manifest["cases"]
        if case["issue_id"] == "SMOKE-STALE-DRAFT"
    ]
    assert len(stale) == 2
    assert ReaderReportValidator.__name__ == "ReaderReportValidator"


def test_valid_reader_report_has_no_validation_issues() -> None:
    inputs = _valid_inputs()
    assert ReaderReportValidator().validate(
        **inputs,
        snapshot=_snapshot(
            inputs["artifacts"],
            ReportConclusionStatus.SUPPORTED,
        ),
    ) == []


def test_typed_claim_kind_requires_anchor_without_verb_heuristics() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        section = next(
            item for item in inputs[stage] if item.section_key == "research_landscape"
        )
        annotation = next(
            item
            for item in section.sentence_annotations
            if item.location.field.value == "lead"
        )
        annotation.text = section.lead = "Method A dominates baseline B."
        annotation.kind = NarrativeSentenceKind.CLAIM
        section.claim_anchors = [
            anchor
            for anchor in section.claim_anchors
            if anchor.location != annotation.location
        ]
        _rebind_section(section)
    _refresh_post_edit_grounding(inputs)

    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in _blocking_codes(inputs)


def test_every_report_owned_sentence_requires_an_exact_typed_annotation() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        section = next(
            item for item in inputs[stage] if item.section_key == "research_landscape"
        )
        section.lead = "A newly inserted untyped sentence."
    _refresh_post_edit_grounding(inputs)

    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in _blocking_codes(inputs)


def test_nonclaim_kind_cannot_bypass_required_evidence_anchor() -> None:
    inputs = _valid_inputs()
    section = next(
        item
        for item in inputs["edited_drafts"]
        if item.section_key == "research_landscape"
    )
    lead = next(
        item
        for item in section.sentence_annotations
        if item.location.field.value == "lead"
    )
    assert lead.kind is NarrativeSentenceKind.TEACHING
    section.claim_anchors = [
        anchor
        for anchor in section.claim_anchors
        if anchor.location != lead.location
    ]
    assert all(anchor.location != lead.location for anchor in section.claim_anchors)

    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in _blocking_codes(inputs)


def test_title_claim_anchor_can_bind_exact_typed_location() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        section = next(
            item for item in inputs[stage] if item.section_key == "conclusion"
        )
        title_annotation = next(
            item
            for item in section.sentence_annotations
            if item.location.field.value == "title"
        )
        title_annotation.kind = NarrativeSentenceKind.CLAIM
        section.claim_anchors.append(
            NarrativeClaimAnchor(
                location=title_annotation.location,
                claim_id="source-e1",
                evidence_ids=["e1"],
                label="fact",
                relationship="support",
            )
        )
        _rebind_section(section)
    _refresh_post_edit_grounding(inputs)

    anchor_issues = [
        issue
        for issue in ReaderReportValidator().validate(**inputs)
        if issue.code == "NARRATIVE_CLAIM_ANCHOR_INVALID"
    ]
    assert anchor_issues == []


def test_anchor_rejects_forged_sentence_hash_and_section_fingerprint() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        section = next(
            item for item in inputs[stage] if item.section_key == "conclusion"
        )
        section.claim_anchors[0].sentence_content_hash = "sha256:" + "a" * 64
        section.claim_anchors[0].section_draft_fingerprint = "sha256:" + "b" * 64

    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in _blocking_codes(inputs)


def test_final_post_edit_grounding_pass_must_bind_exact_draft_and_all_sentences() -> None:
    missing = _valid_inputs()
    missing["reviews"] = [
        review
        for review in missing["reviews"]
        if not isinstance(review, GroundingReview)
    ]
    assert "GROUNDING_CRITICAL_UNRESOLVED" in _blocking_codes(missing)

    stale = _valid_inputs()
    post = next(
        review
        for review in stale["reviews"]
        if isinstance(review, GroundingReview)
    )
    post.draft_fingerprint = "sha256:" + "c" * 64
    post.reviewed_sentence_hashes = post.reviewed_sentence_hashes[:-1]
    assert "GROUNDING_CRITICAL_UNRESOLVED" in _blocking_codes(stale)


def test_post_edit_grounding_must_assess_every_exact_anchor() -> None:
    inputs = _valid_inputs()
    post = next(
        review
        for review in inputs["reviews"]
        if isinstance(review, GroundingReview)
    )
    post.binding_assessments = []

    assert "GROUNDING_CRITICAL_UNRESOLVED" in _blocking_codes(inputs)


def test_hostile_total_pass_cannot_hide_semantically_unrelated_sentence() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        section = next(
            item
            for item in inputs[stage]
            if item.section_key == "conclusion"
        )
        section.paragraphs[0].text = (
            "The lunar calendar has no relationship to the cited method."
        )
        _sync_section_sentences(section)
    inputs["reviews"] = [
        GroundingReview(
            review_stage="post_edit",
            status="pass",
            summary="Hostile aggregate-only pass.",
            draft_fingerprint=narrative_report_fingerprint(
                inputs["edited_drafts"]
            ),
            reviewed_sentence_hashes=[
                narrative_sentence_hash(annotation.text)
                for draft in inputs["edited_drafts"]
                for annotation in draft.sentence_annotations
            ],
            binding_assessments=[],
        ),
        PedagogyReview(status="pass", summary="Readable."),
    ]

    assert "GROUNDING_CRITICAL_UNRESOLVED" in _blocking_codes(inputs)


def test_cross_source_sentence_allows_each_clause_to_bind_its_own_source() -> None:
    sources = [
        "Method A supports Alpha.",
        "Method B supports Beta.",
    ]

    assert _semantic_source_covered(
        "Method A supports Alpha, and Method B supports Beta.",
        sources,
    )
    assert not _semantic_source_covered(
        "Method A supports Beta, and Method B supports Alpha.",
        sources,
    )

    chinese_sources = [
        "流程 A 公开了索引、检索与生成三个可复查步骤。",
        "流程 B 公开了分块策略、检索接口与评估入口。",
    ]
    assert _semantic_source_covered(
        "流程 A 公开了索引、检索与生成三个可复查步骤，"
        "流程 B 公开了分块策略、检索接口与评估入口。",
        chinese_sources,
    )


def test_semantic_revision_locations_return_exact_typed_sentence_keys() -> None:
    inputs = _valid_inputs()
    _replace_conclusion_paragraph(
        inputs,
        "The lunar calendar determines the approved conclusion.",
    )
    paragraph = next(
        item
        for item in inputs["drafts"][0].sentence_annotations
        if item.location.field is NarrativeSentenceField.PARAGRAPH
    )

    locations = ReaderReportValidator().semantic_revision_locations(
        drafts=inputs["drafts"],
        artifacts=inputs["artifacts"],
        evidence_items=inputs["evidence_items"],
    )

    assert locations["conclusion"] == {paragraph.location.model_dump_json()}


@pytest.mark.parametrize(
    ("source_text", "hostile_sentence"),
    [
        (
            "Method A supports the approved conclusion.",
            "Method A contradicts the approved conclusion.",
        ),
        (
            "Method A supports the approved conclusion.",
            "Method A disproves the approved conclusion.",
        ),
        (
            "Method A supports the approved conclusion.",
            "Method A rejects the approved conclusion.",
        ),
        (
            "Method A improves benchmark safety.",
            "Method A reduces benchmark safety.",
        ),
        (
            "Method A is safer on the approved benchmark.",
            "Method A is worse on the approved benchmark.",
        ),
        (
            "Method A causes the approved effect.",
            "Method A prevents the approved effect.",
        ),
        (
            "Method A reached 99% accuracy.",
            "Method A fell to 99% accuracy.",
        ),
        (
            "Method A reached 99% accuracy.",
            "Method A collapsed to 99% accuracy.",
        ),
        (
            "Method A supports the approved conclusion.",
            "Nimbus supports the approved conclusion.",
        ),
        (
            "Method A passed the approved benchmarks.",
            "Method A passed seven approved benchmarks.",
        ),
        (
            "Method A passed the approved benchmarks.",
            "Method A passed one hundred approved benchmarks.",
        ),
        (
            "Method A passed the approved benchmarks.",
            "Method A passed a million approved benchmarks.",
        ),
        (
            "Method A supports the approved conclusion.",
            "Method A does not support the approved conclusion.",
        ),
        (
            "方法甲提高准确率。",
            "方法甲降低准确率。",
        ),
        (
            "方法甲支持结论。",
            "方法甲反驳结论。",
        ),
        (
            "Version v1.2 measured 3.14 ms.",
            "Version v1.2 measured 3.14 s.",
        ),
        (
            "Version v1.2 measured 3.14 ms.",
            "Version v1.3 measured 3.14 ms.",
        ),
        (
            "Method A supports the approved conclusion.",
            "The lunar calendar determines the approved conclusion.",
        ),
        (
            "Method A supports the approved conclusion.",
            "Project Zephyr outperforms method A.",
        ),
        (
            "Method A reached the approved result.",
            "Method A achieved 731 qubits with the invented Nimbus engine.",
        ),
        (
            "Method A reached high accuracy.",
            "Method A produced fewer errors.",
        ),
        (
            "Method A does not support the approved conclusion.",
            "Method A supports the approved conclusion.",
        ),
        (
            "Method A never supports the approved conclusion.",
            "Method A supports the approved conclusion.",
        ),
        (
            "Alpha is safer than Beta.",
            "Beta is safer than Alpha.",
        ),
        (
            "Alpha supports Beta.",
            "Beta supports Alpha.",
        ),
        (
            "Method A outperforms Method B.",
            "Method B outperforms Method A.",
        ),
        (
            "方法甲：不支持方法乙。",
            "方法甲：支持方法乙。",
        ),
        (
            "方法甲：支持方法乙。",
            "方法乙：支持方法甲。",
        ),
        (
            "No method supports the approved conclusion.",
            "The method supports the approved conclusion.",
        ),
        (
            "Method A proceeds without support from Beta.",
            "Method A proceeds with support from Beta.",
        ),
        (
            "方法甲：未支持方法乙。",
            "方法甲：支持方法乙。",
        ),
        (
            (
                "Alpha supports Beta, and Gamma does not support "
                "Delta."
            ),
            "Alpha does not support Delta.",
        ),
        (
            "Alpha supports Beta and Gamma does not support Delta.",
            "Alpha does not support Delta.",
        ),
        (
            "Alpha supports Beta and Gamma contradicts Delta.",
            "Alpha contradicts Delta.",
        ),
        (
            "方法甲支持方法乙，并且方法丙不支持方法丁。",
            "方法甲，不支持方法丁。",
        ),
        (
            "Method A doesn't support Beta.",
            "Method A supports Beta.",
        ),
        (
            "Method A didn't support Beta.",
            "Method A supports Beta.",
        ),
        (
            "Method A isn't safer than Beta.",
            "Method A is safer than Beta.",
        ),
        (
            "Methods A and B aren't equivalent.",
            "Methods A and B are equivalent.",
        ),
        (
            "Method A couldn't support Beta.",
            "Method A supports Beta.",
        ),
        (
            "Method A shouldn't support Beta.",
            "Method A supports Beta.",
        ),
        (
            "Method A can't support Beta.",
            "Method A supports Beta.",
        ),
        (
            "Method A won't support Beta.",
            "Method A supports Beta.",
        ),
        (
            "Method C outperforms Method D.",
            "Method D outperforms Method C.",
        ),
        (
            "method a outperforms method b.",
            "method b outperforms method a.",
        ),
        (
            "model x supports model y.",
            "model y supports model x.",
        ),
        (
            "Arm A outperforms Arm B.",
            "Arm B outperforms Arm A.",
        ),
        (
            "Cohort C supports Cohort D.",
            "Cohort D supports Cohort C.",
        ),
        (
            "variant x improves variant y.",
            "variant y improves variant x.",
        ),
        (
            (
                "Alpha accelerates convergence and "
                "Beta stabilizes training."
            ),
            "Alpha stabilizes training.",
        ),
        (
            "甲组加速收敛并且乙组稳定训练。",
            "甲组稳定训练。",
        ),
        (
            "方案丙优于方案丁。",
            "方案丁优于方案丙。",
        ),
        (
            "组甲支持组乙。",
            "组乙支持组甲。",
        ),
    ],
)
def test_supported_binding_cannot_authorize_changed_relation_entity_or_number(
    source_text: str,
    hostile_sentence: str,
) -> None:
    inputs = _valid_inputs()
    evidence = next(
        item for item in inputs["evidence_items"] if item.id == "e1"
    )
    evidence.quote_or_summary = f"{evidence.quote_or_summary} {source_text}"
    _rebuild_packets(inputs)
    _replace_conclusion_paragraph(inputs, hostile_sentence)

    issues = ReaderReportValidator().validate(**inputs)

    assert any(
        issue.code == "NARRATIVE_CLAIM_ANCHOR_INVALID"
        and issue.section_key == "conclusion"
        and issue.regeneration_target == "conclusion"
        for issue in issues
    )


@pytest.mark.parametrize(
    ("source_text", "source_faithful_sentence"),
    [
        (
            "Method A supports the approved conclusion.",
            "Therefore, method A supports the approved conclusion.",
        ),
        (
            "Method A supports the approved conclusion.",
            "Method A supported the approved conclusion.",
        ),
        (
            "方法甲支持结论。",
            "因此，方法甲支持结论。",
        ),
        (
            "Method A does not support the approved conclusion.",
            "Method A did not support the approved conclusion.",
        ),
        (
            (
                "Alpha does not support Beta, but Gamma supports "
                "the approved conclusion."
            ),
            "Gamma supports the approved conclusion.",
        ),
        (
            "方法甲不支持方法乙。",
            "因此，方法甲不支持方法乙。",
        ),
        (
            "Method A doesn't support Beta.",
            "Method A did not support Beta.",
        ),
        (
            "Method A can't support Beta.",
            "Method A cannot support Beta.",
        ),
        (
            "Arm A outperforms Arm B.",
            "Therefore, Arm A outperforms Arm B.",
        ),
        (
            "Cohort C supports Cohort D.",
            "Cohort C supports Cohort D.",
        ),
        (
            "variant x improves variant y.",
            "variant x improves variant y.",
        ),
        (
            (
                "Alpha accelerates convergence and "
                "Beta stabilizes training."
            ),
            "Therefore, Alpha accelerates convergence.",
        ),
        (
            "甲组加速收敛并且乙组稳定训练。",
            "因此，甲组加速收敛。",
        ),
        (
            "The study improves accuracy.",
            "A study improves accuracy.",
        ),
    ],
)
def test_source_faithful_terms_inflection_and_teaching_connectors_pass(
    source_text: str,
    source_faithful_sentence: str,
) -> None:
    inputs = _valid_inputs()
    evidence = next(
        item for item in inputs["evidence_items"] if item.id == "e1"
    )
    evidence.quote_or_summary = (
        f"{evidence.quote_or_summary} {source_text}"
    )
    _rebuild_packets(inputs)
    _replace_conclusion_paragraph(inputs, source_faithful_sentence)

    issues = ReaderReportValidator().validate(**inputs)

    assert not any(
        issue.code == "NARRATIVE_CLAIM_ANCHOR_INVALID"
        and issue.section_key == "conclusion"
        and issue.regeneration_target == "conclusion"
        for issue in issues
    )


@pytest.mark.parametrize(
    ("source_text", "equivalent_sentence"),
    [
        (
            "Method A passed 7 approved tests.",
            "Method A passed seven approved tests.",
        ),
        (
            "Method A covered 100 approved cases.",
            "Method A covered one hundred approved cases.",
        ),
        (
            "Dataset A contains 1000000 approved rows.",
            "Dataset A contains a million approved rows.",
        ),
        (
            "Method A passed seven approved tests.",
            "Method A passed 7 approved tests.",
        ),
    ],
)
def test_digit_and_explicit_number_word_equivalence_passes_semantic_gate(
    source_text: str,
    equivalent_sentence: str,
) -> None:
    inputs = _valid_inputs()
    evidence = next(
        item for item in inputs["evidence_items"] if item.id == "e1"
    )
    evidence.quote_or_summary = f"{evidence.quote_or_summary} {source_text}"
    _rebuild_packets(inputs)
    _replace_conclusion_paragraph(inputs, equivalent_sentence)

    issues = ReaderReportValidator().validate(**inputs)

    assert not any(
        issue.code == "NARRATIVE_CLAIM_ANCHOR_INVALID"
        and issue.section_key == "conclusion"
        and issue.regeneration_target == "conclusion"
        for issue in issues
    )


def test_unsupported_binding_cannot_be_hidden_by_total_pass() -> None:
    inputs = _valid_inputs()
    post = next(
        review
        for review in inputs["reviews"]
        if isinstance(review, GroundingReview)
    )
    anchor = inputs["edited_drafts"][0].claim_anchors[0]
    post.binding_assessments = [
        GroundingBindingAssessment(
            location=anchor.location,
            sentence_hash=anchor.sentence_content_hash,
            claim_id=anchor.claim_id,
            evidence_ids=anchor.evidence_ids,
            relationship=anchor.relationship,
            status="unsupported",
            rationale="The sentence is semantically unrelated to the cited claim.",
        )
    ]

    assert "GROUNDING_CRITICAL_UNRESOLVED" in _blocking_codes(inputs)


def test_model_supplied_grounding_issue_fingerprint_cannot_forge_resolution() -> None:
    inputs = _valid_inputs()
    forged = "sha256:" + "d" * 64
    exact_draft = narrative_report_fingerprint(inputs["edited_drafts"])
    critical = GroundingReviewIssue(
        issue_code="UNSUPPORTED_CLAIM",
        severity="critical",
        section_key="conclusion",
        paragraph_anchor="p-conclusion",
        claim_id="source-e1",
        revision_instruction="Remove or ground the claim.",
        message="The claim is unsupported.",
        evidence_ids=["e1"],
        issue_fingerprint=forged,
    )
    inputs["reviews"] = [
        GroundingReview(
            review_stage="pre_edit",
            status="needs_revision",
            summary="Critical issue.",
            issues=[critical],
            draft_fingerprint=narrative_report_fingerprint(inputs["drafts"]),
        ),
        GroundingReview(
            review_stage="post_edit",
            status="pass",
            summary="Forged resolution.",
            resolved_issue_fingerprints=[forged],
            draft_fingerprint=exact_draft,
            reviewed_sentence_hashes=[
                narrative_sentence_hash(annotation.text)
                for draft in inputs["edited_drafts"]
                for annotation in draft.sentence_annotations
            ],
        ),
    ]

    assert "GROUNDING_CRITICAL_UNRESOLVED" in _blocking_codes(inputs)


def test_needs_revision_post_review_never_clears_canonical_issue() -> None:
    inputs = _valid_inputs()
    pre_fingerprint = narrative_report_fingerprint(inputs["drafts"])
    forged = "sha256:" + "e" * 64
    critical = GroundingReviewIssue(
        issue_code="UNSUPPORTED_CLAIM",
        severity="critical",
        section_key="conclusion",
        paragraph_anchor="p-conclusion",
        claim_id="source-e1",
        revision_instruction="Remove or ground the claim.",
        message="The claim is unsupported.",
        evidence_ids=["e1"],
        issue_fingerprint=forged,
    )
    inputs["reviews"] = [
        GroundingReview(
            review_stage="pre_edit",
            status="needs_revision",
            summary="Critical issue.",
            issues=[critical],
            draft_fingerprint=pre_fingerprint,
        ),
        GroundingReview(
            review_stage="post_edit",
            status="needs_revision",
            summary="Still requires revision.",
            resolved_issue_fingerprints=[forged],
            draft_fingerprint=narrative_report_fingerprint(
                inputs["edited_drafts"]
            ),
            reviewed_sentence_hashes=[
                narrative_sentence_hash(annotation.text)
                for draft in inputs["edited_drafts"]
                for annotation in draft.sentence_annotations
            ],
        ),
    ]

    assert "GROUNDING_CRITICAL_UNRESOLVED" in _blocking_codes(inputs)


def test_packet_cannot_self_sign_forged_content() -> None:
    inputs = _valid_inputs()
    packet = inputs["packets"]["problem_framing"]
    packet.forbidden_claims.append(
        ForbiddenClaim(topic="forged", reason="model-injected")
    )
    _refresh_packet_fingerprint(inputs, "problem_framing")

    assert "NARRATIVE_GENERATION_INCOMPLETE" in _blocking_codes(inputs)


def test_packet_question_and_scope_must_match_exact_research_brief() -> None:
    inputs = _valid_inputs()
    packet = inputs["packets"]["problem_framing"]
    packet.research_question = "A different research question"
    packet.scope = ["forged scope"]
    _refresh_packet_fingerprint(inputs, "problem_framing")

    assert "NARRATIVE_GENERATION_INCOMPLETE" in _blocking_codes(inputs)


def test_sentence_splitting_preserves_decimal_semver_and_abbreviation() -> None:
    text = (
        "Version v1.2.3 reports 3.14 ms, e.g. on dataset A. "
        "The follow-up remains pending."
    )

    assert split_narrative_sentences(text) == [
        "Version v1.2.3 reports 3.14 ms, e.g. on dataset A.",
        "The follow-up remains pending.",
    ]


def test_real_builder_numeric_packet_accepts_bounded_context_paraphrase() -> None:
    inputs = _valid_inputs()
    evidence = next(
        item for item in inputs["evidence_items"] if item.id == "e1"
    )
    evidence.quote_or_summary = (
        "Version v1.2.3 published in 2024 measured 1.2e-3 s "
        "across 1,000 samples on benchmark Alpha."
    )
    brief = inputs["artifacts"][ArtifactType.RESEARCH_BRIEF].payload
    inputs["packets"] = {
        chapter.section_key: SectionEvidencePacketBuilder().build(
            task_id="t1",
            chapter_plan=chapter,
            research_question=brief.research_question,
            scope=brief.scope,
            artifacts=inputs["artifacts"],
            evidence_items=inputs["evidence_items"],
        )
        for chapter in inputs["outline"].chapter_plans
    }
    paraphrase = (
        "On benchmark Alpha, version v1.2.3 measured 1.2e-3 s "
        "across 1,000 samples in 2024."
    )
    for stage in ("drafts", "edited_drafts"):
        section = next(
            item for item in inputs[stage] if item.section_key == "conclusion"
        )
        section.paragraphs[0].text = paraphrase
        annotation = next(
            item
            for item in section.sentence_annotations
            if item.location.field.value == "paragraph"
        )
        annotation.text = paraphrase
        annotation.kind = NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM
        _rebind_section(section)
    _refresh_post_edit_grounding(inputs)

    assert "NUMERIC_SOURCE_CONTEXT_MISSING" not in _blocking_codes(inputs)


def test_numeric_context_cannot_be_borrowed_from_another_typed_sentence() -> None:
    inputs = _valid_inputs()
    evidence = next(
        item for item in inputs["evidence_items"] if item.id == "e1"
    )
    evidence.quote_or_summary = (
        "Dataset Alpha defines the approved benchmark. Accuracy was 42%."
    )
    _rebuild_packets(inputs)
    report_text = "Accuracy is the target metric. It was 42%."
    for stage in ("drafts", "edited_drafts"):
        section = next(
            item for item in inputs[stage] if item.section_key == "conclusion"
        )
        section.paragraphs[0].text = report_text
        _sync_section_sentences(section)
        paragraph_annotations = [
            item
            for item in section.sentence_annotations
            if item.location.field.value == "paragraph"
        ]
        section.claim_anchors = [
            NarrativeClaimAnchor(
                location=annotation.location,
                paragraph_anchor="p-conclusion",
                sentence_index=annotation.location.sentence_index,
                claim_id="source-e1",
                evidence_ids=["e1"],
                label=ClaimLabel.FACT,
                relationship=NarrativeSupportRelationship.SUPPORT,
            )
            for annotation in paragraph_annotations
        ]
        _rebind_section(section)
    _refresh_post_edit_grounding(inputs)

    assert "NUMERIC_SOURCE_CONTEXT_MISSING" in _blocking_codes(inputs)


def test_legacy_unknown_gap_is_conservatively_decision_controlling() -> None:
    inputs = _valid_inputs()
    evidence_map = inputs["artifacts"][ArtifactType.EVIDENCE_MAP].payload
    evidence_map.coverage_gaps.append(
        CoverageGap(
            topic="legacy runtime gap",
            reason="Legacy record did not classify decision impact.",
            required_evidence=["run log"],
        )
    )

    assert ReaderReportValidator.derive_conclusion_status(
        edited_drafts=inputs["edited_drafts"],
        artifacts=inputs["artifacts"],
        evidence_items=inputs["evidence_items"],
    ) is ReportConclusionStatus.INSUFFICIENT


def test_any_current_task_decision_controlling_gap_forces_insufficient() -> None:
    inputs = _valid_inputs()
    conclusion = next(
        item
        for item in inputs["edited_drafts"]
        if item.section_key == "conclusion"
    )
    assert "source-run1" not in {
        anchor.claim_id for anchor in conclusion.claim_anchors
    }
    evidence_map = inputs["artifacts"][ArtifactType.EVIDENCE_MAP].payload
    evidence_map.coverage_gaps.append(
        CoverageGap(
            topic="runtime cost",
            reason="The current-task run still has an unresolved constraint.",
            required_evidence=["additional run log"],
            controls_decision=True,
            affected_claim_ids=["source-run1"],
        )
    )
    _rebuild_packets(inputs)

    assert ReaderReportValidator.derive_conclusion_status(
        edited_drafts=inputs["edited_drafts"],
        artifacts=inputs["artifacts"],
        evidence_items=inputs["evidence_items"],
    ) is ReportConclusionStatus.INSUFFICIENT
    assert _blocking_codes(inputs) == {"CONCLUSION_STATUS_MISMATCH"}


def test_arbitrary_recommendation_scenario_is_not_a_typed_condition() -> None:
    inputs = _valid_inputs()
    conclusion = next(
        item
        for item in inputs["edited_drafts"]
        if item.section_key == "conclusion"
    )
    conclusion.claim_anchors = []
    decision = inputs["artifacts"][ArtifactType.DECISION_MEMO].payload
    recommendation = decision.recommendations[0]
    recommendation.id = "recommendation-a"
    recommendation.condition_trigger_ids = ["missing-trigger"]
    decision.decision_triggers = [
        DecisionTrigger(
            id="unrelated-trigger",
            condition="A different condition",
            action="Do something else",
            recommendation_ids=["other-recommendation"],
            evidence_ids=["e1"],
            relationship="condition_for",
        )
    ]

    assert ReaderReportValidator.derive_conclusion_status(
        edited_drafts=inputs["edited_drafts"],
        artifacts=inputs["artifacts"],
        evidence_items=inputs["evidence_items"],
    ) is ReportConclusionStatus.INSUFFICIENT


def test_whitespace_trigger_cannot_make_recommendation_conditional() -> None:
    inputs = _valid_inputs()
    conclusion = next(
        item
        for item in inputs["edited_drafts"]
        if item.section_key == "conclusion"
    )
    conclusion.claim_anchors = []
    decision = inputs["artifacts"][ArtifactType.DECISION_MEMO].payload
    recommendation = decision.recommendations[0]
    recommendation.id = "recommendation-a"
    recommendation.condition_trigger_ids = ["trigger-a"]
    trigger = DecisionTrigger(
        id="trigger-a",
        condition="A bounded condition",
        action="Use method B",
        recommendation_ids=["recommendation-a"],
        evidence_ids=["e1"],
        relationship="condition_for",
    )
    decision.decision_triggers = [
        trigger.model_copy(update={"condition": " ", "action": "\t"})
    ]

    assert ReaderReportValidator.derive_conclusion_status(
        edited_drafts=inputs["edited_drafts"],
        artifacts=inputs["artifacts"],
        evidence_items=inputs["evidence_items"],
    ) is ReportConclusionStatus.INSUFFICIENT


def test_model_copy_decision_gap_without_affected_claims_is_insufficient() -> None:
    inputs = _valid_inputs()
    evidence_map = inputs["artifacts"][ArtifactType.EVIDENCE_MAP].payload
    gap = CoverageGap(
        topic="runtime cost",
        reason="No benchmark exists.",
        required_evidence=["run log"],
        controls_decision=True,
        affected_claim_ids=["source-e1"],
    )
    evidence_map.coverage_gaps.append(
        gap.model_copy(update={"affected_claim_ids": []})
    )

    assert ReaderReportValidator.derive_conclusion_status(
        edited_drafts=inputs["edited_drafts"],
        artifacts=inputs["artifacts"],
        evidence_items=inputs["evidence_items"],
    ) is ReportConclusionStatus.INSUFFICIENT


def test_model_copy_invalid_decision_ids_are_conservative_and_do_not_crash() -> None:
    inputs = _valid_inputs()
    conclusion = next(
        item
        for item in inputs["edited_drafts"]
        if item.section_key == "conclusion"
    )
    conclusion.claim_anchors = []
    decision = inputs["artifacts"][ArtifactType.DECISION_MEMO].payload
    recommendation = decision.recommendations[0]
    trigger = decision.decision_triggers[0]
    decision.recommendations = [
        recommendation.model_copy(
            update={
                "id": "recommendation-a",
                "condition_trigger_ids": ["trigger-a", "trigger-a", None],
            }
        )
    ]
    decision.decision_triggers = [
        trigger.model_copy(
            update={
                "id": "trigger-a",
                "condition": None,
                "recommendation_ids": [
                    "recommendation-a",
                    "recommendation-a",
                    None,
                ],
                "relationship": "condition_for",
            }
        )
    ]

    assert ReaderReportValidator.derive_conclusion_status(
        edited_drafts=inputs["edited_drafts"],
        artifacts=inputs["artifacts"],
        evidence_items=inputs["evidence_items"],
    ) is ReportConclusionStatus.INSUFFICIENT


def test_generic_term_overlap_does_not_hide_research_object_mismatch() -> None:
    inputs = _valid_inputs()
    inputs["outline"].central_question = (
        "How should method B be evaluated for the approved scope?"
    )

    assert _blocking_codes(inputs) == {"RESEARCH_OBJECT_MISMATCH"}


def test_same_object_different_research_question_is_rejected() -> None:
    inputs = _valid_inputs()
    inputs["outline"].central_question = "Should repo:a use tabs?"
    for packet in inputs["packets"].values():
        packet.scope = ["repo:a"]

    issues = ReaderReportValidator._validate_research_object(
        inputs["outline"],
        inputs["packets"],
    )

    assert {issue.code for issue in issues} == {"RESEARCH_OBJECT_MISMATCH"}


def test_packet_integrity_rebuilds_with_finalized_outline_question() -> None:
    inputs = _valid_inputs()
    finalized_question = "How should repo:a be assessed for teaching?"
    inputs["outline"].central_question = finalized_question
    for section_key, packet in inputs["packets"].items():
        packet.research_question = finalized_question
        _refresh_packet_fingerprint(inputs, section_key)

    issues = ReaderReportValidator().validate(**inputs)

    assert not any(
        issue.code == "NARRATIVE_GENERATION_INCOMPLETE"
        and issue.section_key is not None
        for issue in issues
    )


def test_claim_anchor_rejects_stale_packet_evidence_projection() -> None:
    inputs = _valid_inputs()
    inputs["packets"]["conclusion"].evidence[0].source_uri = "repo://stale"
    _refresh_packet_fingerprint(inputs, "conclusion")

    assert _blocking_codes(inputs) == {
        "NARRATIVE_CLAIM_ANCHOR_INVALID",
        "NARRATIVE_GENERATION_INCOMPLETE",
    }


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
        _sync_section_sentences(draft)
    _refresh_post_edit_grounding(inputs)

    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in _blocking_codes(inputs)


def test_every_unanchored_list_or_teaching_sentence_is_blocking() -> None:
    factual = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        draft = next(
            item
            for item in factual[stage]
            if item.section_key == "research_landscape"
        )
        draft.project_implications = ["Method A outperforms method B."]
        _sync_section_sentences(draft)
        annotation = next(
            item
            for item in draft.sentence_annotations
            if item.location.field.value == "project_implication"
        )
        annotation.kind = NarrativeSentenceKind.CLAIM
    _refresh_post_edit_grounding(factual)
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
        _sync_section_sentences(draft)
        annotation = next(
            item
            for item in draft.sentence_annotations
            if item.location.field.value == "paragraph"
        )
        annotation.kind = NarrativeSentenceKind.TEACHING
    _refresh_post_edit_grounding(teaching)
    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in _blocking_codes(teaching)


def test_anchored_teaching_explanation_can_use_pedagogical_vocabulary() -> None:
    inputs = _valid_inputs()
    _replace_conclusion_paragraph(
        inputs,
        "A teaching scaffold separates mechanism reasoning from evaluation uncertainty.",
    )
    for stage in ("drafts", "edited_drafts"):
        draft = next(
            item for item in inputs[stage] if item.section_key == "conclusion"
        )
        paragraph = next(
            item
            for item in draft.sentence_annotations
            if item.location.field.value == "paragraph"
        )
        paragraph.kind = NarrativeSentenceKind.TEACHING
        _rebind_section(draft)
    _refresh_post_edit_grounding(inputs)

    issues = ReaderReportValidator().validate(**inputs)

    assert not any(
        issue.code == "NARRATIVE_CLAIM_ANCHOR_INVALID"
        and issue.section_key == "conclusion"
        and issue.regeneration_target == "conclusion"
        for issue in issues
    )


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
        _sync_section_sentences(draft)
        for annotation in draft.sentence_annotations:
            if annotation.location.field.value in {"title", "lead"}:
                annotation.kind = NarrativeSentenceKind.CLAIM
        forbidden_locations = {
            annotation.location.model_dump_json()
            for annotation in draft.sentence_annotations
            if annotation.location.field.value in {"title", "lead"}
        }
        draft.claim_anchors = [
            anchor
            for anchor in draft.claim_anchors
            if (
                anchor.location is None
                or anchor.location.model_dump_json()
                not in forbidden_locations
            )
        ]
        _rebind_section(draft)
    _refresh_post_edit_grounding(inputs)

    fields = {
        issue.field
        for issue in ReaderReportValidator().validate(**inputs)
        if issue.code == "NARRATIVE_CLAIM_ANCHOR_INVALID"
    }
    assert "drafts.research_landscape.title.0" in fields
    assert "drafts.research_landscape.lead.0" in fields


def test_runtime_sentence_requires_a_same_sentence_current_task_run_log() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        draft = inputs[stage][0]
        draft.paragraphs[0].text = (
            "The repository documents a prior benchmark. "
            "We ran the local benchmark."
        )
        _sync_section_sentences(draft)
        paragraph_sentences = [
            item
            for item in draft.sentence_annotations
            if item.location.field.value == "paragraph"
        ]
        paragraph_sentences[0].kind = NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM
        paragraph_sentences[1].kind = NarrativeSentenceKind.RUNTIME_CLAIM
        draft.claim_anchors = [
            NarrativeClaimAnchor(
                location=paragraph_sentences[0].location,
                claim_id="source-e1",
                evidence_ids=["e1"],
                label=ClaimLabel.FACT,
                relationship=NarrativeSupportRelationship.SUPPORT,
            ),
            NarrativeClaimAnchor(
                location=paragraph_sentences[1].location,
                claim_id="source-run1",
                evidence_ids=["run1"],
                label=ClaimLabel.FACT,
                relationship=NarrativeSupportRelationship.SUPPORT,
            ),
        ]
        _rebind_section(draft)
    _refresh_post_edit_grounding(inputs)

    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" not in _blocking_codes(inputs)

    for stage in ("drafts", "edited_drafts"):
        anchors = inputs[stage][0].claim_anchors
        anchors[0].location, anchors[1].location = (
            anchors[1].location,
            anchors[0].location,
        )
        _rebind_section(inputs[stage][0])
    _refresh_post_edit_grounding(inputs)
    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" in _blocking_codes(inputs)

    for stage in ("drafts", "edited_drafts"):
        anchor = inputs[stage][0].claim_anchors[0]
        inputs[stage][0].claim_anchors = [anchor]
        _rebind_section(inputs[stage][0])
    _refresh_post_edit_grounding(inputs)
    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" in _blocking_codes(inputs)


def test_runtime_policy_covers_lists_and_distinguishes_attribution_and_proposals() -> None:
    runtime_list = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        section = runtime_list[stage][0]
        section.limitations = ["We ran the local benchmark."]
        _sync_section_sentences(section)
        annotation = next(
            item
            for item in section.sentence_annotations
            if item.location.field.value == "limitation"
        )
        annotation.kind = NarrativeSentenceKind.RUNTIME_CLAIM
        section.claim_anchors.append(
            NarrativeClaimAnchor(
                location=annotation.location,
                claim_id="source-e1",
                evidence_ids=["e1"],
                label=ClaimLabel.FACT,
                relationship=NarrativeSupportRelationship.SUPPORT,
            )
        )
        _rebind_section(section)
    _refresh_post_edit_grounding(runtime_list)
    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" in _blocking_codes(runtime_list)

    attributed = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        section = attributed[stage][0]
        section.paragraphs[0].text = (
            "The repository documents a prior benchmark run."
        )
        _sync_section_sentences(section)
        annotation = next(
            item
            for item in section.sentence_annotations
            if item.location.field.value == "paragraph"
        )
        annotation.kind = NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM
        _rebind_section(section)
    _refresh_post_edit_grounding(attributed)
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
        experiment.claim_anchors = []
        _sync_section_sentences(experiment)
        annotation = next(
            item
            for item in experiment.sentence_annotations
            if item.location.field.value == "paragraph"
        )
        annotation.kind = NarrativeSentenceKind.PROPOSAL
    _refresh_post_edit_grounding(proposed)
    assert "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED" not in _blocking_codes(
        proposed
    )


def test_self_runtime_language_takes_precedence_over_source_attribution() -> None:
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        section = inputs[stage][0]
        section.paragraphs[0].text = (
            "The paper reported that we ran the local benchmark."
        )
        _sync_section_sentences(section)
        annotation = next(
            item
            for item in section.sentence_annotations
            if item.location.field.value == "paragraph"
        )
        annotation.kind = NarrativeSentenceKind.RUNTIME_CLAIM
        _rebind_section(section)
    _refresh_post_edit_grounding(inputs)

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
    pre_fingerprint = narrative_report_fingerprint(inputs["drafts"])
    canonical_issue_id = canonical_grounding_issue_fingerprint(
        critical,
        draft_fingerprint=pre_fingerprint,
    )
    inputs["reviews"] = [
        GroundingReview(
            review_stage="pre_edit",
            status="needs_revision",
            summary="Critical issue.",
            issues=[critical],
            draft_fingerprint=pre_fingerprint,
        ),
        GroundingReview(
            review_stage="post_edit",
            status="pass",
            summary="Critical issue resolved.",
            resolved_issue_fingerprints=[canonical_issue_id],
            draft_fingerprint=narrative_report_fingerprint(
                inputs["edited_drafts"]
            ),
            reviewed_sentence_hashes=[
                narrative_sentence_hash(annotation.text)
                for draft in inputs["edited_drafts"]
                for annotation in draft.sentence_annotations
            ],
            binding_assessments=_supported_binding_assessments(
                inputs["edited_drafts"]
            ),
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


def test_unknown_decision_controlling_gap_is_conservatively_insufficient() -> None:
    inputs = _valid_inputs()
    inputs["artifacts"][ArtifactType.EVIDENCE_MAP].payload.coverage_gaps.append(
        CoverageGap(
            topic="runtime cost",
            reason="No benchmark exists.",
            required_evidence=["run log"],
            controls_decision=True,
            affected_claim_ids=["missing-claim"],
        )
    )

    assert ReaderReportValidator.derive_conclusion_status(
        edited_drafts=inputs["edited_drafts"],
        artifacts=inputs["artifacts"],
        evidence_items=inputs["evidence_items"],
    ) is ReportConclusionStatus.INSUFFICIENT


def test_numeric_observation_requires_current_packet_evidence_and_full_context() -> None:
    wrong_evidence = _valid_inputs()
    evidence = next(
        item for item in wrong_evidence["evidence_items"] if item.id == "e1"
    )
    evidence.quote_or_summary = (
        "The benchmark accuracy was 42% on dataset-a-v1."
    )
    _rebuild_packets(wrong_evidence)
    wrong_evidence["packets"]["conclusion"].allowed_numeric_observations[0].evidence_ids = [
        "missing"
    ]
    _refresh_packet_fingerprint(wrong_evidence, "conclusion")
    for stage in ("drafts", "edited_drafts"):
        section = wrong_evidence[stage][0]
        section.paragraphs[0].text = (
            "The benchmark accuracy was 42% on dataset-a-v1."
        )
        _sync_section_sentences(section)
    _refresh_post_edit_grounding(wrong_evidence)
    assert "NUMERIC_SOURCE_CONTEXT_MISSING" in _blocking_codes(wrong_evidence)

    partial_context = _valid_inputs()
    evidence = next(
        item for item in partial_context["evidence_items"] if item.id == "e1"
    )
    evidence.quote_or_summary = (
        "The benchmark accuracy was 42% on dataset-a-v1."
    )
    _rebuild_packets(partial_context)
    for stage in ("drafts", "edited_drafts"):
        section = partial_context[stage][0]
        section.paragraphs[0].text = "It was 42%."
        _sync_section_sentences(section)
    _refresh_post_edit_grounding(partial_context)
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
    evidence = next(item for item in inputs["evidence_items"] if item.id == "e1")
    evidence.quote_or_summary = text
    _rebuild_packets(inputs)
    for stage in ("drafts", "edited_drafts"):
        section = inputs[stage][0]
        section.paragraphs[0].text = text
        _sync_section_sentences(section)
    _refresh_post_edit_grounding(inputs)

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
        _sync_section_sentences(draft)
        for annotation in draft.sentence_annotations:
            if annotation.location.field.value in {
                "lead",
                "project_implication",
            }:
                annotation.kind = NarrativeSentenceKind.CLAIM
        forbidden_locations = {
            annotation.location.model_dump_json()
            for annotation in draft.sentence_annotations
            if annotation.location.field.value
            in {"lead", "project_implication"}
        }
        draft.claim_anchors = [
            anchor
            for anchor in draft.claim_anchors
            if (
                anchor.location is None
                or anchor.location.model_dump_json()
                not in forbidden_locations
            )
        ]
        _rebind_section(draft)
    _refresh_post_edit_grounding(inputs)

    issues = ReaderReportValidator().validate(**inputs)
    fields = {
        issue.field
        for issue in issues
        if issue.code == "NARRATIVE_CLAIM_ANCHOR_INVALID"
    }
    assert {
        "drafts.research_landscape.lead.0",
        "drafts.research_landscape.project_implication.0",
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
                value["drafts"].append(deepcopy(value["drafts"][3])),
                value["edited_drafts"].append(
                    deepcopy(value["edited_drafts"][3])
                ),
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
    if expected_code == "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME":
        annotation = next(
            item
            for item in inputs["edited_drafts"][0].sentence_annotations
            if item.location.field.value == "paragraph"
        )
        annotation.kind = NarrativeSentenceKind.RUNTIME_CLAIM
    elif expected_code == "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED":
        experiment = next(
            item
            for item in inputs["edited_drafts"]
            if item.section_key == "experiment_plan"
        )
    for draft in inputs["drafts"] + inputs["edited_drafts"]:
        _sync_section_sentences(draft)
        for anchor in draft.claim_anchors:
            if anchor.location is not None:
                continue
            anchor.location = next(
                annotation.location
                for annotation in draft.sentence_annotations
                if (
                    annotation.location.field.value == "paragraph"
                    and annotation.location.paragraph_anchor
                    == anchor.paragraph_anchor
                    and annotation.location.sentence_index
                    == anchor.sentence_index
                )
            )
        _rebind_section(draft)
    if expected_code == "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME":
        annotation = next(
            item
            for item in inputs["edited_drafts"][0].sentence_annotations
            if item.location.field.value == "paragraph"
        )
        annotation.kind = NarrativeSentenceKind.RUNTIME_CLAIM
        _rebind_section(inputs["edited_drafts"][0])
    elif expected_code == "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED":
        experiment = next(
            item
            for item in inputs["edited_drafts"]
            if item.section_key == "experiment_plan"
        )
        annotation = next(
            item
            for item in experiment.sentence_annotations
            if item.location.field.value == "paragraph"
        )
        annotation.kind = NarrativeSentenceKind.RUNTIME_CLAIM
        _rebind_section(experiment)
    if expected_code != "GROUNDING_CRITICAL_UNRESOLVED":
        _refresh_post_edit_grounding(inputs)

    assert _blocking_codes(inputs) == {expected_code}


def test_allowed_number_requires_value_unit_context_and_packet_provenance() -> None:
    inputs = _valid_inputs()
    text = "The benchmark accuracy was 42% on dataset-a-v1."
    evidence = next(item for item in inputs["evidence_items"] if item.id == "e1")
    evidence.quote_or_summary = text
    _rebuild_packets(inputs)
    for stage in ("drafts", "edited_drafts"):
        section = inputs[stage][0]
        section.paragraphs[0].text = text
        _sync_section_sentences(section)
    _refresh_post_edit_grounding(inputs)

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
    conclusion_plan = next(
        chapter
        for chapter in inputs["outline"].chapter_plans
        if chapter.section_key == "conclusion"
    )
    conclusion_plan.required_claim_ids.append("pending-conclusion")
    _rebuild_packets(inputs)
    for drafts_key in ("drafts", "edited_drafts"):
        conclusion = inputs[drafts_key][0]
        conclusion.paragraphs[0].text = fixture["conclusion_text"]
        conclusion.claim_anchors = [
            *[
                anchor
                for anchor in conclusion.claim_anchors
                if anchor.location is not None
                and anchor.location.field.value != "paragraph"
            ],
            NarrativeClaimAnchor(
                paragraph_anchor="p-conclusion",
                claim_id="pending-conclusion",
                label=ClaimLabel.PENDING,
                relationship=NarrativeSupportRelationship.GAP,
            )
        ]
        _sync_section_sentences(conclusion)
        pending_anchor = next(
            anchor
            for anchor in conclusion.claim_anchors
            if anchor.claim_id == "pending-conclusion"
        )
        pending_anchor.location = next(
            annotation.location
            for annotation in conclusion.sentence_annotations
            if annotation.location.field.value == "paragraph"
        )
        _rebind_section(conclusion)
    _refresh_post_edit_grounding(inputs)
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
    assert not evaluation.is_blocked, [
        (issue.code, issue.field, issue.claim_id)
        for issue in reader_issues
        if issue.blocking
    ]
