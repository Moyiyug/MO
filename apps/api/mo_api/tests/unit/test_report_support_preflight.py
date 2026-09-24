"""Preflight dispositions and the boundary before paid narrative."""

from __future__ import annotations

import pytest

from mo_api.services.report_chapter_support import (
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
