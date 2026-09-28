"""Preflight dispositions and the boundary before paid narrative."""

from __future__ import annotations

import pytest

from mo_api.services.report_chapter_support import (
    assert_section_writable,
    build_section_packet,
    compile_chapter_support,
    server_outline_issues,
)
from mo_api.services.report_support_policy import SupportUseError, resolve_support
from mo_api.services.reader_report_outline import ReaderReportOutlineFinalizer
from mo_api.tests.helpers.report_support_cases import (
    make_support_case,
    support_template_names,
)
from mo_api.tests.unit.test_reader_report_pipeline import FakeStages, _pipeline, _seed_approved_context
from mo_api.tests.unit.test_report_support_contract import _owner_outline


def test_templates_change_emphasis_without_requiring_a_fact_claim():
    signatures = set()
    for template in support_template_names():
        case = make_support_case("proposal-only", template)
        result = case.preflight()
        assert result.disposition == "bounded"
        signatures.add(
            tuple(
                requirement.requirement_id
                for chapter in result.chapters
                for requirement in chapter.requirements
            )
        )
    assert len(signatures) == 4


def test_unknown_support_token_is_rejected():
    case = make_support_case("evidence-map-only")
    with pytest.raises(SupportUseError) as caught:
        resolve_support(case.catalog, "missing-token", "source_attribution")
    assert caught.value.code == "EVIDENCE_REFERENCE_INVALID"


def test_v2_question_does_not_force_a_repository_name():
    case = make_support_case("evidence-map-only")
    assert "RESEARCH_OBJECT_MISMATCH" not in server_outline_issues(
        case.contract.goal, case.contract
    )
    outline = _owner_outline(case)
    outline.central_question = "How should the approved method be assessed?"
    result = ReaderReportOutlineFinalizer().finalize(
        outline, case.context, artifacts=case.artifacts
    )
    assert "RESEARCH_OBJECT_MISMATCH" in result.blocking_issue_codes


def test_contradiction_packet_keeps_both_sources():
    case = make_support_case("contradiction-both-sides")
    chapter = case.chapter(case.preflight(), "gaps_and_contradictions")
    packet = build_section_packet(
        case.contract,
        case.catalog,
        chapter,
        case.context.evidence_items,
    )
    assert {"ev-left", "ev-right"} <= {item.id for item in packet.evidence}
    assert any(relation.kind == "contradiction" for relation in packet.relations)


def test_invalid_catalog_dispositions_without_a_model_call():
    case = make_support_case("evidence-map-only")
    invalid = case.catalog.model_copy(update={"task_id": "other-task"})
    calls: list[str] = []
    result = compile_chapter_support(case.contract, invalid)
    assert result.disposition == "invalid"
    assert "SUPPORT_PLAN_INVALID" in result.issue_codes
    assert calls == []


def test_anchored_bounded_chapter_stays_writable():
    case = make_support_case("evidence-map-only")
    result = case.preflight()
    chapter = case.chapter(result, "conclusion")
    assert chapter.write_disposition == "write"
    assert chapter.blocking_codes == ()
    packet = build_section_packet(
        case.contract,
        case.catalog,
        chapter,
        case.context.evidence_items,
    )
    assert_section_writable(packet)


def test_empty_method_comparison_chapter_is_blocked():
    case = make_support_case("evidence-map-only")
    chapter = case.chapter(case.preflight(), "method_comparison")
    assert chapter.write_disposition == "block"
    assert chapter.blocking_codes == ("EMPTY_SUPPORT_PACKET",)
    packet = build_section_packet(
        case.contract,
        case.catalog,
        chapter,
        case.context.evidence_items,
    )
    with pytest.raises(SupportUseError) as caught:
        assert_section_writable(packet)
    assert caught.value.code == "EMPTY_SUPPORT_PACKET"


def test_stored_default_does_not_make_an_old_packet_writable():
    from mo_api.models.report_support import (
        ChapterRequirement,
        ChapterSupportPlan,
        SectionEvidencePacketV2,
        SupportEntry,
        SupportOrigin,
    )
    from mo_api.models.report_v3 import ArtifactReference, ReportConclusionStatus
    from mo_api.models.research_artifact import ArtifactType
    from mo_api.services.report_context import source_fingerprint

    origin = SupportOrigin(
        artifact=ArtifactReference(
            artifact_type=ArtifactType.METHOD_ASSESSMENT,
            artifact_id="artifact-1",
            version=1,
        ),
        pointer="/claims/0",
        value_hash=source_fingerprint({"value": "anchored"}),
    )
    entry = SupportEntry(
        support_id="support-1",
        kind="claim",
        origin=origin,
        claim_id="claim-1",
        label=None,
        text="anchored",
        evidence_refs=(),
        depends_on=(),
        allowed_uses=("assertion",),
        requires_user_review=True,
    )
    chapter = ChapterSupportPlan(
        section_key="method_comparison",
        owner_artifact_type=ArtifactType.METHOD_ASSESSMENT,
        requirements=(
            ChapterRequirement(
                requirement_id="method_comparison.compare",
                purpose="compare",
                required_use="assertion",
                support_ids=("support-1",),
                gap_ids=(),
                status="bounded",
            ),
        ),
        support_ids=("support-1",),
        conclusion_ceiling=ReportConclusionStatus.INSUFFICIENT,
        dependency_fingerprint="sha256:" + "d" * 64,
    )
    assert chapter.write_disposition == "block"
    assert chapter.blocking_codes == ()
    packet = SectionEvidencePacketV2(
        task_id="t1",
        section_key="method_comparison",
        contract_fingerprint="sha256:" + "b" * 64,
        chapter_plan=chapter,
        selected_support_entries=(entry,),
        evidence=(),
        relations=(),
        allowed_numeric_observations=(),
        fingerprint="sha256:" + "e" * 64,
    )
    with pytest.raises(SupportUseError) as caught:
        assert_section_writable(packet)
    assert caught.value.code == "REQUIREMENT_UNSATISFIED"


@pytest.mark.asyncio
async def test_section_writer_does_not_send_an_empty_production_packet(engine):
    from mo_api.services.reader_report_llm import ReaderReportSectionWriter
    from mo_api.services.report_chapter_support import build_section_packet, compile_chapter_support
    from mo_api.services.report_research_contract import freeze_research_contract
    from mo_api.services.report_support_catalog import build_support_catalog
    from mo_api.tests.helpers.report_production_case import build_unsupported_production_case
    from mo_api.tests.unit.test_reader_report_pipeline import _outline

    case = build_unsupported_production_case(engine)
    contract = freeze_research_contract(case.context)
    catalog = build_support_catalog(contract, case.artifacts, case.context.evidence_items)
    chapter = next(
        item
        for item in compile_chapter_support(contract, catalog).chapters
        if item.section_key == "method_comparison"
    )
    packet = build_section_packet(
        contract,
        catalog,
        chapter,
        case.context.evidence_items,
    )
    writer = ReaderReportSectionWriter(gateway=case.gateway)
    with pytest.raises(SupportUseError) as caught:
        await writer.write_all(
            _outline(case.context.task.output_language.value),
            {packet.section_key: packet},
        )
    assert caught.value.code == "EMPTY_SUPPORT_PACKET"
    assert case.gateway.send_count == 0


@pytest.mark.asyncio
async def test_structural_failure_stops_before_paid_narrative(engine, monkeypatch):
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )
    stages = FakeStages()
    from sqlmodel import Session

    from mo_api.models.research_artifact import ArtifactType

    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        source = pipeline.artifacts[ArtifactType.EVIDENCE_MAP].claims[0]
        artifacts = dict(pipeline.artifacts)
        artifacts[ArtifactType.DECISION_MEMO] = artifacts[ArtifactType.DECISION_MEMO].model_copy(
            update={"claims": [source.model_copy(update={"claim": source.claim + " changed"})]}
        )
        pipeline.artifacts = artifacts
        with pytest.raises(Exception):
            await pipeline.generate("t1")
    assert stages.call_counts["outline"] == 0
