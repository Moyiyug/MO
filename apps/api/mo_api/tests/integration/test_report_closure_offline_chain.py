"""Offline closure chain. Only the model gateway is fake.

Eight chapters, four templates, and write / bounded_gap / block stay on the
real builders, V2 catalog, section writer, strict parser, validator, operation
repositories, recovery service, and read API. This test does not call a
provider, approve a plan, or create a report from GET.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import pytest
from sqlmodel import Session, func, select

from mo_api.models.enums import TaskStatus
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS
from mo_api.models.research_generation import (
    GenerationOperationStatus,
    ResearchGenerationOperation,
)
from mo_api.services.artifact_validation import ClaimEvidenceValidator, ValidationIssue
from mo_api.services.reader_report_llm import ReaderReportSectionWriter
from mo_api.services.reader_report_validation import ReaderReportValidator
from mo_api.services.report_chapter_support import (
    build_section_packet,
    compile_chapter_support,
)
from mo_api.services.report_research_contract import freeze_research_contract
from mo_api.services.report_support_catalog import build_support_catalog
from mo_api.services.report_recovery_service import ReportRecoveryService
from mo_api.services.report_support_policy import SupportUseError
from mo_api.storage.report_v3_repository import ResearchGenerationOperationRepository
from mo_api.storage.repositories import (
    PlanRepository,
    ReportGenerationOperationRepository,
    TaskRepository,
)
from mo_api.storage.tables import (
    PendingInterruptTable,
    ReportBudgetGrantTable,
    ReportSnapshotTable,
)
from mo_api.tests.helpers.report_production_case import (
    build_unsupported_production_case,
    persist_production_context,
)
from mo_api.tests.helpers.report_support_cases import (
    make_support_case,
    support_template_names,
)
from mo_api.tests.unit.test_reader_report_llm import AsyncFakeGateway
from mo_api.tests.unit.test_reader_report_pipeline import _outline

_TEMPLATES = (
    "research_landscape",
    "reproduction_review",
    "method_selection",
    "experiment_planning",
)
_REPOS = (
    "https://github.com/keras-team/keras",
    "https://github.com/facebookresearch/detectron2",
    "https://github.com/apple-aiml-research/ml-cvnets",
)
_FORBIDDEN_IDS = {
    "5b82785d9da24ee98a3b4ca4176ec6c9",
    "f343b9a43db84e1dbf9bfd262f417986",
    "b56d6c99ad3c4c8b98158758901df50c",
}
_NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def _section_key(messages: list[dict]) -> str:
    user = next(item["content"] for item in messages if item["role"] == "user")
    start = user.index("<untrusted_source_data>\n") + len("<untrusted_source_data>\n")
    end = user.index("\n</untrusted_source_data>")
    payload = json.loads(user[start:end])
    return str(payload["section_evidence_packet"]["section_key"])


def _generation_json(section_key: str) -> str:
    from mo_api.models.reader_report import (
        NarrativeAnchorBinding,
        NarrativeParagraph,
        NarrativeSectionGeneration,
        NarrativeSentenceBinding,
        NarrativeSentenceLocation,
    )

    anchor = f"{section_key}-p1"
    return NarrativeSectionGeneration(
        section_key=section_key,
        title=f"{section_key} title",
        lead=f"{section_key} stays bounded.",
        paragraphs=[
            NarrativeParagraph(
                anchor=anchor,
                text="The note stays inside the supplied packet.",
            )
        ],
        sentence_bindings=[
            NarrativeSentenceBinding(
                location=NarrativeSentenceLocation(field="title"),
                kind="teaching",
            ),
            NarrativeSentenceBinding(
                location=NarrativeSentenceLocation(field="lead"),
                kind="limitation",
                anchors=[
                    NarrativeAnchorBinding(
                        claim_id="offline-unbound-claim",
                        label="pending",
                        relationship="gap",
                    )
                ],
            ),
            NarrativeSentenceBinding(
                location=NarrativeSentenceLocation(
                    field="paragraph",
                    paragraph_anchor=anchor,
                ),
                kind="limitation",
                anchors=[
                    NarrativeAnchorBinding(
                        claim_id="offline-unbound-claim",
                        label="pending",
                        relationship="gap",
                    )
                ],
            ),
        ],
    ).model_dump_json()


def _respond(_profile, messages, _index) -> str:
    return _generation_json(_section_key(messages))


def _packets(contract, catalog, evidence):
    preflight = compile_chapter_support(contract, catalog)
    packets = {
        chapter.section_key: build_section_packet(
            contract,
            catalog,
            chapter,
            evidence,
        )
        for chapter in preflight.chapters
    }
    return preflight, packets


async def _refuse_blocked(packet, outline) -> None:
    gateway = AsyncFakeGateway(_respond)
    writer = ReaderReportSectionWriter(gateway=gateway)
    expected = (
        "EMPTY_SUPPORT_PACKET"
        if "EMPTY_SUPPORT_PACKET" in packet.chapter_plan.blocking_codes
        else "REQUIREMENT_UNSATISFIED"
    )
    with pytest.raises(SupportUseError) as caught:
        await writer.write_all(outline, {packet.section_key: packet})
    assert caught.value.code == expected
    assert gateway.calls == []


async def _parse_writable(packet, outline):
    gateway = AsyncFakeGateway(_respond)
    writer = ReaderReportSectionWriter(gateway=gateway)
    result = await writer.write_all(outline, {packet.section_key: packet})
    assert list(result.completed) == [packet.section_key]
    assert packet.section_key not in result.failed
    assert set(result.failed) == set(CANONICAL_SECTION_KEYS) - {packet.section_key}
    assert len(gateway.calls) == 1
    assert gateway.calls[0]["recipe_id"] == "report.section"
    draft = result.completed[packet.section_key]
    assert draft.section_key == packet.section_key
    assert draft.lead == f"{packet.section_key} stays bounded."
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", draft.claim_anchors[0].sentence_content_hash)
    return draft


async def _parse_writable_set(packets, outline):
    gateway = AsyncFakeGateway(_respond)
    writer = ReaderReportSectionWriter(gateway=gateway)
    result = await writer.write_all(outline, packets)
    assert set(result.completed) == set(packets)
    assert set(result.failed) == set(CANONICAL_SECTION_KEYS) - set(packets)
    assert len(gateway.calls) == len(packets)
    assert {call["recipe_id"] for call in gateway.calls} == {"report.section"}
    drafts = [result.completed[key] for key in packets]
    for draft in drafts:
        assert draft.lead == f"{draft.section_key} stays bounded."
        assert re.fullmatch(
            r"sha256:[0-9a-f]{64}",
            draft.claim_anchors[0].sentence_content_hash,
        )
    return drafts


def _count(engine, table, task_id: str) -> int:
    with Session(engine) as session:
        return int(
            session.exec(
                select(func.count())
                .select_from(table)
                .where(table.task_id == task_id)
            ).one()
        )


@pytest.mark.asyncio
async def test_offline_chain_covers_templates_chapters_and_dispositions(
    engine, client, monkeypatch
) -> None:
    # Legacy writer contract: one bindings call per section (write_first has its own tests).
    from mo_api.config import get_settings

    monkeypatch.setattr(get_settings(), "report_section_write_contract", "bindings")
    assert support_template_names() == _TEMPLATES
    assert _FORBIDDEN_IDS.isdisjoint(set(_TEMPLATES))
    for template in _TEMPLATES:
        case = make_support_case("evidence-map-only", template)
        assert case.catalog is not None
        assert case.contract.template == template
        preflight, packets = _packets(
            case.contract,
            case.catalog,
            case.context.evidence_items,
        )
        assert [chapter.section_key for chapter in preflight.chapters] == list(
            CANONICAL_SECTION_KEYS
        )
        dispositions = {chapter.write_disposition for chapter in preflight.chapters}
        assert "write" in dispositions
        assert "block" in dispositions
        outline = _outline(case.context.task.output_language.value)
        writable = next(
            chapter for chapter in preflight.chapters if chapter.write_disposition == "write"
        )
        blocked = next(
            chapter for chapter in preflight.chapters if chapter.write_disposition == "block"
        )
        await _refuse_blocked(packets[blocked.section_key], outline)
        parsed = await _parse_writable(packets[writable.section_key], outline)
        assert parsed.title == f"{writable.section_key} title"

    case = build_unsupported_production_case(engine)
    assert case.task_id not in _FORBIDDEN_IDS
    assert tuple(case.context.task.repo_urls) == _REPOS
    assert "runtime/mo.db" not in str(case.engine.url).replace("\\", "/")
    with Session(engine) as session:
        persist_production_context(session, case)
    contract = freeze_research_contract(case.context)
    catalog = build_support_catalog(
        contract,
        case.artifacts,
        case.context.evidence_items,
    )
    preflight, packets = _packets(
        contract,
        catalog,
        case.context.evidence_items,
    )
    assert preflight.disposition == "bounded"
    assert [chapter.section_key for chapter in preflight.chapters] == list(
        CANONICAL_SECTION_KEYS
    )
    by_disposition = {
        chapter.section_key: chapter.write_disposition for chapter in preflight.chapters
    }
    assert "write" in by_disposition.values()
    assert by_disposition["decision_path"] == "bounded_gap"
    assert by_disposition["method_comparison"] == "block"
    outline = _outline("zh")
    await _refuse_blocked(packets["method_comparison"], outline)
    writable = {
        key: packet
        for key, packet in packets.items()
        if packet.chapter_plan.write_disposition != "block"
    }
    assert set(writable) == set(CANONICAL_SECTION_KEYS) - {"method_comparison"}
    assert packets["decision_path"].chapter_plan.write_disposition == "bounded_gap"
    drafts = await _parse_writable_set(writable, outline)

    artifact_issues = ClaimEvidenceValidator().validate(
        task_id=case.task_id,
        artifacts=case.artifacts,
        evidence_items=list(case.context.evidence_items),
    )
    assert all(isinstance(issue, ValidationIssue) for issue in artifact_issues)
    assert "REQUIRED_ARTIFACT_MISSING" not in {issue.code for issue in artifact_issues}

    from mo_api.services.reader_report_evidence import SectionEvidencePacketBuilder

    builder = SectionEvidencePacketBuilder()
    v1_packets = {
        plan.section_key: builder.build(
            task_id=case.task_id,
            chapter_plan=plan,
            research_question=case.context.task.goal,
            scope=list(case.context.task.repo_urls),
            artifacts=case.artifacts,
            evidence_items=list(case.context.evidence_items),
        )
        for plan in outline.chapter_plans
    }
    narrative_issues = ReaderReportValidator().validate(
        outline=outline,
        packets=v1_packets,
        drafts=drafts,
        reviews=[],
        edited_drafts=drafts,
        artifacts=case.artifacts,
        evidence_items=list(case.context.evidence_items),
        output_language=case.context.task.output_language,
        support_entries=tuple(
            entry
            for packet in packets.values()
            for entry in packet.selected_support_entries
        ),
    )
    codes = {issue.code for issue in narrative_issues}
    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in codes
    assert "NARRATIVE_SECTION_MISSING" in codes
    assert all(isinstance(issue, ValidationIssue) for issue in narrative_issues)

    operation_key = f"{case.task_id}:offline-closure"
    with Session(engine) as session:
        claimed = ResearchGenerationOperationRepository(session).claim(
            ResearchGenerationOperation(
                operation_key=operation_key,
                task_id=case.task_id,
                owner="offline-closure",
                target_kind="report",
                target_key="full",
                input_fingerprint=contract.fingerprint,
                status=GenerationOperationStatus.RUNNING,
                started_at=_NOW,
            )
        )
        session.commit()
        bound = ReportGenerationOperationRepository(session).bind_reader_contract_mode(
            task_id=case.task_id,
            operation_key=f"{case.task_id}:reader-offline",
            owner_id="reader-pipeline",
            mode="v2",
        )
    assert claimed.result_snapshot_id is None
    assert claimed.status is GenerationOperationStatus.RUNNING
    assert bound == "v2"

    def counts():
        return {
            "snapshots": _count(engine, ReportSnapshotTable, case.task_id),
            "interrupts": _count(engine, PendingInterruptTable, case.task_id),
            "grants": _count(engine, ReportBudgetGrantTable, case.task_id),
        }

    before = counts()
    assert before == {"snapshots": 0, "interrupts": 0, "grants": 0}
    report = await client.get(f"/api/tasks/{case.task_id}/report")
    progress = await client.get(f"/api/tasks/{case.task_id}/report/progress")
    quality = await client.get(f"/api/tasks/{case.task_id}/report/quality")
    task = await client.get(f"/api/tasks/{case.task_id}")
    assert report.status_code == 404
    assert progress.status_code == 200
    assert quality.status_code == 409
    assert task.status_code == 200
    assert task.json()["status"] == TaskStatus.WAITING_USER_APPROVAL.value
    assert counts() == before
    with Session(engine) as session:
        plan = PlanRepository(session).get_latest_row(case.task_id)
        assert plan is not None and plan.approved is True
        stored = TaskRepository(session).get(case.task_id)
        assert stored is not None
        assert stored.status is TaskStatus.WAITING_USER_APPROVAL

    with Session(engine) as session:
        interrupt_id = ReportRecoveryService(session).open_wait(
            case.task_id,
            plan_version=2,
            manifest_fingerprint=contract.fingerprint,
            failure_code="EVIDENCE_INSUFFICIENT",
            failure_data={"request_state": "not_sent", "code": "EMPTY_SUPPORT_PACKET"},
        )
    assert interrupt_id not in _FORBIDDEN_IDS
    assert counts()["snapshots"] == 0
    assert counts()["grants"] == 0
    idle = await client.get(f"/api/tasks/{case.task_id}/report")
    assert idle.status_code == 404
    assert counts()["snapshots"] == 0
    with Session(engine) as session:
        still_waiting = TaskRepository(session).get(case.task_id)
        assert still_waiting is not None
        assert still_waiting.status is TaskStatus.WAITING_USER_APPROVAL

    rejected = await client.post(
        f"/api/tasks/{case.task_id}/report/recovery",
        json={
            "interrupt_id": interrupt_id,
            "idempotency_key": "offline-reject-chain",
            "expected_plan_version": 2,
            "expected_manifest_fingerprint": contract.fingerprint,
            "action": "reject",
            "acknowledge_possible_duplicate_charge": False,
        },
    )
    assert rejected.status_code == 200
    body = rejected.json()
    assert body["status"] == "rejected"
    assert body["requires_explicit_execute"] is False
    assert body["grant_id"] is None
    assert body["task_status"] == TaskStatus.FAILED.value
    with Session(engine) as session:
        failed = TaskRepository(session).get(case.task_id)
        assert failed is not None
        assert failed.status is TaskStatus.FAILED
        operation = ResearchGenerationOperationRepository(session).get(operation_key)
        assert operation is not None
        assert operation.result_snapshot_id is None
        assert operation.status is GenerationOperationStatus.RUNNING
    final_counts = counts()
    assert final_counts["snapshots"] == 0
    assert final_counts["grants"] == 0
    reread = await client.get(f"/api/tasks/{case.task_id}/report")
    assert reread.status_code == 404
    assert counts()["snapshots"] == 0
