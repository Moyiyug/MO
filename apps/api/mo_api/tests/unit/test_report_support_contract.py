"""Production-shaped support cases for the eight report failure shapes."""

from __future__ import annotations

from pathlib import Path

import pytest

from mo_api.models.reader_report import ReaderReportChapterPlan, ReaderReportOutline
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS, ReportConclusionStatus
from mo_api.models.research_artifact import ArtifactType, AuthoringSource, EvidenceMapPayload
from mo_api.services.artifact_builders import (
    BUILD_ORDER,
    ArtifactBuildRequest,
    ArtifactBuilderRegistry,
)
from mo_api.services.reader_report_evidence import SectionEvidencePacketBuilder
from mo_api.services.reader_report_outline import ReaderReportOutlineFinalizer
from mo_api.services.report_chapter_support import build_section_packet, compile_chapter_support
from mo_api.services.report_support_catalog import SupportCatalogError, build_support_catalog
from mo_api.services.report_v3_renderer import SECTION_ARTIFACT_OWNER
from mo_api.tests.helpers.report_support_cases import (
    load_support_cases,
    make_support_case,
    support_shape_names,
    support_template_names,
)

_SHAPES = {
    "evidence-map-only",
    "no-evidence",
    "proposal-only",
    "same-id-different-content",
    "cross-task",
    "chinese-synonym",
    "contradiction-both-sides",
    "legacy-source-claim",
}
_TEMPLATES = (
    "research_landscape",
    "reproduction_review",
    "method_selection",
    "experiment_planning",
)


def test_fixture_lists_eight_shapes_and_four_templates():
    assert set(support_shape_names()) == _SHAPES
    assert support_template_names() == _TEMPLATES
    assert len(support_shape_names()) == 8


@pytest.mark.parametrize("template", _TEMPLATES)
@pytest.mark.parametrize("name", sorted(_SHAPES))
def test_support_case_uses_production_builders(name: str, template: str):
    case = make_support_case(name, template)
    fresh = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=case.context, generation_reason="workflow")
    )
    assert case.contract.template == template
    assert case.contract.task_id == case.context.task.task_id
    for kind in ArtifactType:
        artifact = case.artifacts[kind]
        assert artifact.provenance.authoring_source is AuthoringSource.DETERMINISTIC_BUILDER
        assert [claim.model_dump() for claim in artifact.claims] == [
            claim.model_dump() for claim in fresh[kind].claims
        ]
        assert artifact.artifact_type is kind
        assert artifact.task_id == case.contract.task_id

    claim_owners = [kind for kind, artifact in case.artifacts.items() if artifact.claims]
    evidence_map = case.artifacts[ArtifactType.EVIDENCE_MAP]
    experiment = case.artifacts[ArtifactType.EXPERIMENT_PLAN]
    if name == "no-evidence":
        assert case.context.evidence_items == []
        assert claim_owners == []
        assert evidence_map.payload.coverage_gaps
    elif name == "proposal-only":
        assert experiment.claims == []
        assert experiment.payload.hypotheses
        assert claim_owners == []
    elif name == "cross-task":
        assert any(item.task_id != case.contract.task_id for item in case.context.evidence_items)
        assert claim_owners == [ArtifactType.EVIDENCE_MAP]
        assert case.catalog is None
        assert case.catalog_error == "EVIDENCE_REFERENCE_INVALID"
    else:
        assert claim_owners == [ArtifactType.EVIDENCE_MAP]
        assert all(claim.id.startswith("source-") for claim in evidence_map.claims)

    if name == "same-id-different-content":
        assert case.alternate_evidence[0].id == case.context.evidence_items[0].id
        assert (
            case.alternate_evidence[0].quote_or_summary
            != case.context.evidence_items[0].quote_or_summary
        )
        with pytest.raises(SupportCatalogError) as caught:
            build_support_catalog(
                case.contract,
                case.artifacts,
                [*case.context.evidence_items, *case.alternate_evidence],
            )
        assert caught.value.code == case.duplicate_body_error

    if name == "chinese-synonym":
        assert case.contract.output_language == "zh"
        texts = [item.quote_or_summary for item in case.context.evidence_items]
        assert len(texts) == 2 and texts[0] != texts[1]
        entries = [
            entry for entry in case.catalog.entries if entry.kind == "source_observation"
        ]
        assert {entry.text for entry in entries} >= set(texts)
        assert len({entry.support_id for entry in entries}) == len(entries)

    if name == "contradiction-both-sides":
        assert fresh[ArtifactType.EVIDENCE_MAP].payload.contradictions == []
        payload = evidence_map.payload
        assert isinstance(payload, EvidenceMapPayload)
        assert payload.contradictions[0].left.evidence_ids
        assert payload.contradictions[0].right.evidence_ids
        assert payload.contradictions[0].left.summary != payload.contradictions[0].right.summary
        assert any(relation.kind == "contradiction" for relation in case.catalog.relations)

    if name == "legacy-source-claim":
        source = next(entry for entry in case.catalog.entries if entry.claim_id == "source-ev-source")
        assert source.kind == "source_observation"
        assert source.allowed_uses == ("source_attribution",)

    if case.catalog is None:
        return
    result = case.preflight()
    assert result.disposition == case.expected_disposition
    assert {chapter.section_key for chapter in result.chapters} == set(SECTION_ARTIFACT_OWNER)
    assert all(
        requirement.purpose.startswith(f"{template}:")
        for chapter in result.chapters
        for requirement in chapter.requirements
    )
    if name == "contradiction-both-sides":
        assert case.chapter(result, "conclusion").conclusion_ceiling.value == "insufficient"


def test_each_shape_changes_fingerprint_across_templates():
    for name in support_shape_names():
        fingerprints = {
            make_support_case(name, template).contract.fingerprint
            for template in support_template_names()
        }
        assert len(fingerprints) == 4


def _owner_outline(case, required_claim_ids: list[str] | None = None) -> ReaderReportOutline:
    """Natural chapter owners. Claims stay where the production builder put them."""
    selected = list(required_claim_ids or [])
    return ReaderReportOutline(
        title="Local method teaching outline",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["local-method mechanism", "local-method tradeoff"],
        prerequisite_concepts=["mechanism"],
        core_terms=["local-method", "mechanism", "tradeoff", "uncertainty"],
        central_question="How should example/local-method be assessed?",
        argument_thesis="The local-method evidence stays bounded.",
        chapter_plans=[
            ReaderReportChapterPlan(
                section_key=key,
                purpose=f"Teach the local-method {key} mechanism tradeoff uncertainty",
                questions=[f"How does local-method handle {key} tradeoff uncertainty?"],
                concepts=[
                    "local-method mechanism",
                    "local-method tradeoff",
                    "local-method uncertainty",
                ],
                allowed_artifact_types=[SECTION_ARTIFACT_OWNER[key]],
                required_claim_ids=selected,
                required_evidence_topics=[],
                planned_examples=[],
                forbidden_overclaims=[],
                required_ideas=[
                    "local-method mechanism",
                    "local-method tradeoff",
                    "local-method uncertainty",
                ],
            )
            for key in CANONICAL_SECTION_KEYS
        ],
        common_misconceptions=[],
        expected_conclusion_status=ReportConclusionStatus.INSUFFICIENT,
        evidence_gap_summary=[],
        language=case.context.task.output_language.value,
    )


def test_current_gate_hides_evidence_map_claims_from_owner_chapters():
    case = make_support_case("evidence-map-only")
    source = case.artifacts[ArtifactType.EVIDENCE_MAP].claims[0]
    assert case.artifacts[ArtifactType.EXPERIMENT_PLAN].claims == []
    result = ReaderReportOutlineFinalizer().finalize(
        _owner_outline(case),
        case.context,
        artifacts=case.artifacts,
    )
    assert "CHAPTER_CLAIM_SOURCE_MISSING" in result.blocking_issue_codes
    assert "CHAPTER_REQUIRED_CLAIM_MISSING" in result.blocking_issue_codes
    feedback = " ".join(result.retry_feedback)
    assert "experiment_plan" in feedback
    assert source.id in {
        claim.id for claim in case.artifacts[ArtifactType.EVIDENCE_MAP].claims
    }


def test_current_packet_drops_source_claim_outside_allowed_types():
    case = make_support_case("evidence-map-only")
    source_id = case.artifacts[ArtifactType.EVIDENCE_MAP].claims[0].id
    chapter = next(
        item
        for item in _owner_outline(case, [source_id]).chapter_plans
        if item.section_key == "experiment_plan"
    )
    hidden = SectionEvidencePacketBuilder().build(
        task_id=case.contract.task_id,
        chapter_plan=chapter,
        research_question=case.context.task.goal,
        scope=list(case.contract.approved_objects),
        artifacts=case.artifacts,
        evidence_items=case.context.evidence_items,
    )
    assert hidden.support_relationships == []
    assert any(
        item.claim_id == source_id and "allowed task artifacts" in item.reason
        for item in hidden.forbidden_claims
    )
    chapter.allowed_artifact_types = [ArtifactType.EVIDENCE_MAP]
    visible = SectionEvidencePacketBuilder().build(
        task_id=case.contract.task_id,
        chapter_plan=chapter,
        research_question=case.context.task.goal,
        scope=list(case.contract.approved_objects),
        artifacts=case.artifacts,
        evidence_items=case.context.evidence_items,
    )
    assert any(item.claim_id == source_id for item in visible.support_relationships)


def test_v2_experiment_chapter_cites_evidence_map_source_without_type_filter():
    case = make_support_case("evidence-map-only")
    source_id = case.artifacts[ArtifactType.EVIDENCE_MAP].claims[0].id
    chapter = case.chapter(case.preflight(), "experiment_plan")
    packet = build_section_packet(
        case.contract,
        case.catalog,
        chapter,
        case.context.evidence_items,
    )
    cited = {entry.claim_id for entry in packet.selected_support_entries}
    assert source_id in cited, (
        "missing shared support parser: experiment_plan cannot cite the "
        "evidence-map source claim without allowed_artifact_types"
    )


_BANNED_INCIDENT_TEXT = (
    "f76dbc773f27498b8fd294eb74c63c2d",
    "infiniflow",
    "ragflow",
)


def test_fixture_keeps_incident_shape_without_real_identifiers():
    document = load_support_cases()
    raw = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "research_quality"
        / "report-support-v2-cases.json"
    ).read_text(encoding="utf-8")
    lowered = raw.casefold()
    for banned in _BANNED_INCIDENT_TEXT:
        assert banned not in lowered
    shape = document["incident_shape"]
    assert shape["codes"] == [
        "CHAPTER_CLAIM_SOURCE_MISSING",
        "LEARNING_OBJECTIVE_UNCOVERED",
    ]
    case = make_support_case("evidence-map-only")
    counts = [len(case.artifacts[kind].claims) for kind in BUILD_ORDER]
    assert counts == shape["claim_counts"]
    result = ReaderReportOutlineFinalizer().finalize(
        _owner_outline(case),
        case.context,
        artifacts=case.artifacts,
    )
    feedback = " ".join(result.retry_feedback)
    assert "CHAPTER_CLAIM_SOURCE_MISSING" in result.blocking_issue_codes
    for section_key in shape["chapters_missing_source"]:
        assert section_key in feedback


def test_unrelated_claim_does_not_invalidate_proposal_chapter():
    case = make_support_case("proposal-only")
    before = compile_chapter_support(case.contract, case.catalog)
    after = compile_chapter_support(case.contract, case.with_unrelated_claim())
    assert case.chapter(before, "experiment_plan") == case.chapter(after, "experiment_plan")


def test_relevant_counterevidence_changes_conclusion_ceiling():
    case = make_support_case("evidence-map-only")
    before = compile_chapter_support(case.contract, case.with_method_fact())
    after = compile_chapter_support(case.contract, case.with_relevant_counterevidence())
    assert case.chapter(before, "conclusion").conclusion_ceiling.value != "insufficient"
    assert case.chapter(after, "conclusion").conclusion_ceiling.value == "insufficient"
