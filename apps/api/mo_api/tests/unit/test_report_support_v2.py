"""Report support contract V2: preflight, history, regeneration, and recovery."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlmodel import Session, select

from mo_api.models.enums import EvidenceStrength, OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.execution_control import InterruptKind, InterruptStatus
from mo_api.models.report_recovery import ApprovedBudget, ReportRecoveryRequest
from mo_api.models.report_regeneration import RegenerationPlanCreate
from mo_api.models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    QualityDimension,
    QualityDimensionResult,
    ReportQualityEvaluation,
    ReportSectionV3,
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.artifact_builders import ArtifactBuildRequest, ArtifactBuilderRegistry
from mo_api.services.execution_service import ExecutionConflictError, ExecutionService
from mo_api.services.report_budget import reserve_concurrently
from mo_api.services.report_chapter_support import compile_chapter_support
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_evidence_index import ReportEvidenceIndexService
from mo_api.services.report_generation_failure import (
    classify_transport_failure,
    should_automatically_resend,
    version_bump_authorizes_paid_call,
)
from mo_api.services.report_reader_mode import reader_contract_mode
from mo_api.services.report_recovery_service import ReportRecoveryError, ReportRecoveryService
from mo_api.services.report_regeneration_plan import ReportRegenerationPlanService
from mo_api.services.report_research_contract import freeze_research_contract
from mo_api.services.report_service import ReportService
from mo_api.services.report_support_catalog import SupportCatalogError, build_support_catalog
from mo_api.services.report_support_dependencies import (
    assemble_regenerated_sections,
    plan_targeted_regeneration,
)
from mo_api.services.report_support_policy import validate_bindings
from mo_api.services.report_v3_regeneration import (
    ReportV3Error,
    ResearchReportRegenerationService,
    _ERROR_NEXT_ACTIONS,
)
from mo_api.services.report_v3_renderer import SECTION_ARTIFACT_OWNER
from mo_api.services.state_machine import can_transition
from mo_api.storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from mo_api.storage.repositories import EvidenceRepository, PendingInterruptRepository, TaskRepository
from mo_api.storage.tables import ReportSnapshotTable, TaskTable
from mo_api.tests.unit.test_reader_report_pipeline import FakeStages, _pipeline, _seed_approved_context

NOW = datetime(2026, 9, 24, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _legacy_evidence_gate(monkeypatch):
    """这些用例验证旧门禁。"""
    from mo_api.config import get_settings

    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", "legacy")


def _artifacts(session: Session, task_id: str = "t1"):
    context = ReportContextService(session).build(task_id)
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=context, generation_reason="workflow")
    )
    from mo_api.storage.research_artifact_repository import ResearchArtifactRepository

    repository = ResearchArtifactRepository(session)
    artifacts = {kind: repository.create_next(built[kind]) for kind in ArtifactType}
    session.commit()
    return context, artifacts


def test_reader_contract_mode_defaults_to_legacy(monkeypatch):
    from mo_api.config import Settings, get_settings

    monkeypatch.delenv("REPORT_READER_CONTRACT_MODE", raising=False)
    # Exercise the shipped default, independently of the developer's .env mode.
    monkeypatch.setattr("mo_api.services.report_reader_mode.get_settings", lambda: Settings(_env_file=None))
    get_settings.cache_clear()
    try:
        assert reader_contract_mode() == "legacy"
    finally:
        get_settings.cache_clear()


def test_reader_contract_mode_env_override_does_not_change_code_default(monkeypatch):
    from mo_api.config import Settings, get_settings

    assert Settings.model_fields["report_reader_contract_mode"].default == "legacy"
    monkeypatch.delenv("REPORT_READER_CONTRACT_MODE", raising=False)
    monkeypatch.setenv("REPORT_READER_CONTRACT_MODE", "v2")
    get_settings.cache_clear()
    try:
        assert reader_contract_mode() == "v2"
    finally:
        get_settings.cache_clear()


def test_invalid_reader_contract_mode_fails_at_startup(monkeypatch):
    from pydantic import ValidationError

    from mo_api.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("REPORT_READER_CONTRACT_MODE", "beta")
    try:
        with pytest.raises(ValidationError):
            get_settings()
    finally:
        get_settings.cache_clear()


def test_production_preflight_is_bounded_and_keeps_source_claims(engine):
    with Session(engine) as session:
        _seed_approved_context(session)
        context, artifacts = _artifacts(session)
    contract = freeze_research_contract(context)
    catalog = build_support_catalog(contract, artifacts, context.evidence_items)
    result = compile_chapter_support(contract, catalog)
    assert result.disposition in {"ready", "bounded", "waiting_user", "invalid"}
    assert result.disposition == "bounded"
    source = next(item for item in catalog.entries if item.claim_id == "source-e1")
    assert source.kind == "source_observation"
    assert source.allowed_uses == ("source_attribution",)
    assert "assertion" not in source.allowed_uses
    assert result.chapters[CANONICAL_SECTION_KEYS.index("conclusion")].owner_artifact_type is (
        ArtifactType.DECISION_MEMO
    )
    assert SECTION_ARTIFACT_OWNER["conclusion"] is ArtifactType.DECISION_MEMO


def test_unrelated_claim_does_not_change_experiment_plan(engine):
    with Session(engine) as session:
        _seed_approved_context(session)
        context, artifacts = _artifacts(session)
    contract = freeze_research_contract(context)
    catalog = build_support_catalog(contract, artifacts, context.evidence_items)
    before = compile_chapter_support(contract, catalog)
    extra = artifacts[ArtifactType.RESEARCH_LANDSCAPE].claims
    from mo_api.models.evidence import ReportClaim

    landscape = artifacts[ArtifactType.RESEARCH_LANDSCAPE].model_copy(
        update={
            "claims": [
                *extra,
                ReportClaim(
                    id="landscape-unrelated",
                    claim="an unrelated landscape note",
                    label="fact",
                    evidence_ids=["e1"],
                ),
            ]
        }
    )
    changed = dict(artifacts)
    changed[ArtifactType.RESEARCH_LANDSCAPE] = landscape
    updated = build_support_catalog(contract, changed, context.evidence_items)
    after = compile_chapter_support(contract, updated)
    assert before.chapters[5] == after.chapters[5]
    assert catalog.fingerprint != updated.fingerprint


def test_relevant_counterclaim_tightens_decision_ceiling(engine):
    with Session(engine) as session:
        _seed_approved_context(session)
        context, artifacts = _artifacts(session)
    from mo_api.models.evidence import ReportClaim
    from mo_api.models.research_artifact import (
        Contradiction,
        EvidenceMapPayload,
        EvidenceSide,
    )

    claim = ReportClaim(
        id="compare-1",
        claim="method A ranks above method B on the shared metric",
        label="fact",
        evidence_ids=["e1"],
    )
    changed = dict(artifacts)
    changed[ArtifactType.METHOD_ASSESSMENT] = artifacts[ArtifactType.METHOD_ASSESSMENT].model_copy(
        update={"claims": [claim]}
    )
    contract = freeze_research_contract(context)
    before = compile_chapter_support(
        contract, build_support_catalog(contract, changed, context.evidence_items)
    )
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP]
    payload = evidence_map.payload.model_copy(
        update={
            "contradictions": [
                Contradiction(
                    topic="ranking",
                    left=EvidenceSide(summary="higher", evidence_ids=["e1"]),
                    right=EvidenceSide(summary="lower", evidence_ids=["e1"]),
                )
            ]
        }
    )
    assert isinstance(payload, EvidenceMapPayload)
    changed[ArtifactType.EVIDENCE_MAP] = evidence_map.model_copy(update={"payload": payload})
    after = compile_chapter_support(
        contract, build_support_catalog(contract, changed, context.evidence_items)
    )
    before_ceiling = before.chapters[0].conclusion_ceiling
    after_ceiling = after.chapters[0].conclusion_ceiling
    assert after_ceiling.value == "insufficient"
    assert before_ceiling.value != "insufficient"


def test_same_claim_id_different_content_is_rejected(engine):
    with Session(engine) as session:
        _seed_approved_context(session)
        context, artifacts = _artifacts(session)
    source = artifacts[ArtifactType.EVIDENCE_MAP].claims[0]
    changed = dict(artifacts)
    changed[ArtifactType.DECISION_MEMO] = artifacts[ArtifactType.DECISION_MEMO].model_copy(
        update={"claims": [source.model_copy(update={"claim": source.claim + " changed"})]}
    )
    contract = freeze_research_contract(context)
    with pytest.raises(SupportCatalogError) as caught:
        build_support_catalog(contract, changed, context.evidence_items)
    assert caught.value.code == "CLAIM_ID_COLLISION"


def test_unique_alias_resolves_and_ambiguous_alias_is_rejected():
    from mo_api.services.report_support_policy import SupportUseError, canonical_support_id

    draft, packet, catalog = _binding_case("下一步实验设计。", "proposal")
    entry = catalog.entries[0].model_copy(update={"claim_id": "alias-unique"})
    catalog = catalog.model_copy(update={"entries": (entry,)})
    assert canonical_support_id(catalog, "alias-unique") == entry.support_id
    twin = entry.model_copy(update={"support_id": "support-2"})
    collided = catalog.model_copy(update={"entries": (entry, twin)})
    with pytest.raises(SupportUseError) as caught:
        canonical_support_id(collided, "alias-unique")
    assert caught.value.code == "CLAIM_ID_COLLISION"
    changed = packet.model_copy(
        update={
            "selected_support_entries": (
                entry.model_copy(
                    update={
                        "origin": entry.origin.model_copy(
                            update={"value_hash": "sha256:" + "9" * 64}
                        )
                    }
                ),
            )
        }
    )
    from mo_api.services.report_support_policy import resolve_packet_support

    with pytest.raises(SupportUseError) as hashed:
        resolve_packet_support(catalog, changed, entry.support_id, "planned_action")
    assert hashed.value.code == "EVIDENCE_REFERENCE_INVALID"


@pytest.mark.asyncio
async def test_missing_v2_packet_blocks_before_outline(engine, monkeypatch):
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.services.report_support_policy import SupportUseError

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )

    def _missing_packet(*_args, **_kwargs):
        raise SupportUseError("EVIDENCE_REFERENCE_INVALID", "packet missing")

    monkeypatch.setattr(
        "mo_api.services.report_chapter_support.build_section_packet",
        _missing_packet,
    )
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        with pytest.raises(ReaderReportPipelineError) as caught:
            await pipeline.generate("t1")
    assert caught.value.failure_code == "V2_PACKET_MISSING"
    assert stages.call_counts["outline"] == 0
    assert all(not key.startswith("section:") or value == 0 for key, value in stages.call_counts.items())


@pytest.mark.asyncio
async def test_zero_outline_calls_on_structural_invalidity(engine, monkeypatch):
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )
    stages = FakeStages()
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
    print("OBSERVATION: zero outline calls on structural invalidity")


def test_sentence_blocks_fake_completion_and_reproduction():
    from mo_api.models.reader_report import NarrativeParagraph, NarrativeSentenceLocation
    from mo_api.models.report_support import NarrativeSectionDraftV2, SentenceBindingV2

    # Bindings are checked against the catalog; the packet may be empty when the
    # support id is still resolved from the catalog itself.
    from mo_api.tests.unit.test_report_support_v2 import _binding_case

    draft, packet, catalog = _binding_case("实验已经验证方案优于基线。", "proposal")
    issues = validate_bindings(draft, packet, catalog)
    assert "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED" in {item.code for item in issues}
    draft, packet, catalog = _binding_case("来源已复现成功。", "source_attribution")
    issues = validate_bindings(draft, packet, catalog)
    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" in {item.code for item in issues}
    draft, packet, catalog = _binding_case("准确率提升 12%。", "structural")
    issues = validate_bindings(draft, packet, catalog)
    assert "ASSERTION_KIND_MISMATCH" in {item.code for item in issues}
    del NarrativeParagraph, NarrativeSentenceLocation, NarrativeSectionDraftV2, SentenceBindingV2


def _binding_case(text: str, kind: str):
    from mo_api.models.enums import ClaimLabel
    from mo_api.models.reader_report import NarrativeParagraph, NarrativeSentenceField, NarrativeSentenceLocation
    from mo_api.models.report_support import (
        EvidenceRef,
        NarrativeSectionDraftV2,
        ResearchContract,
        SectionEvidencePacketV2,
        SentenceBindingV2,
        SupportCatalog,
        SupportEntry,
        SupportOrigin,
    )
    from mo_api.models.report_v3 import ArtifactReference, ReportConclusionStatus
    from mo_api.models.report_support import ChapterRequirement, ChapterSupportPlan
    from mo_api.services.report_context import source_fingerprint

    origin = SupportOrigin(
        artifact=ArtifactReference(
            artifact_type=ArtifactType.EXPERIMENT_PLAN,
            artifact_id="artifact-1",
            version=1,
        ),
        pointer="/payload/hypotheses/0",
        value_hash=source_fingerprint({"value": text}),
    )
    entry = SupportEntry(
        support_id="support-1",
        kind="proposal" if kind == "proposal" else "source_observation",
        origin=origin,
        claim_id="source-e1" if kind == "source_attribution" else None,
        label=ClaimLabel.FACT if kind == "source_attribution" else None,
        text=text,
        evidence_refs=(EvidenceRef(evidence_id="e1", content_hash="sha256:" + "a" * 64),),
        depends_on=(),
        allowed_uses=("planned_action",) if kind == "proposal" else ("source_attribution",),
        requires_user_review=True,
    )
    if kind == "structural":
        entry = entry.model_copy(
            update={"kind": "constraint", "allowed_uses": ("scope",), "claim_id": None, "label": None}
        )
    catalog = SupportCatalog(
        task_id="t1",
        contract_fingerprint="sha256:" + "b" * 64,
        entries=(entry,),
        relations=(),
        fingerprint="sha256:" + "c" * 64,
    )
    chapter = ChapterSupportPlan(
        section_key="experiment_plan",
        owner_artifact_type=ArtifactType.EXPERIMENT_PLAN,
        requirements=(
            ChapterRequirement(
                requirement_id="experiment_plan.proposal",
                purpose="proposal",
                required_use="planned_action" if kind == "proposal" else "source_attribution",
                support_ids=(entry.support_id,),
                gap_ids=(),
                status="bounded",
            ),
        ),
        support_ids=(entry.support_id,),
        conclusion_ceiling=ReportConclusionStatus.INSUFFICIENT,
        dependency_fingerprint="sha256:" + "d" * 64,
    )
    packet = SectionEvidencePacketV2(
        task_id="t1",
        section_key="experiment_plan",
        contract_fingerprint=catalog.contract_fingerprint,
        chapter_plan=chapter,
        selected_support_entries=(entry,),
        evidence=(),
        relations=(),
        allowed_numeric_observations=(),
        fingerprint="sha256:" + "e" * 64,
    )
    binding_kind = kind if kind != "structural" else "structural"
    draft = NarrativeSectionDraftV2(
        section_key="experiment_plan",
        title="实验计划",
        lead=text,
        paragraphs=(NarrativeParagraph(anchor="p1", text=text),),
        teaching_examples=(),
        misconception_corrections=(),
        project_implications=(),
        limitations=(),
        follow_up_questions=(),
        bindings=(
            SentenceBindingV2(
                location=NarrativeSentenceLocation(field=NarrativeSentenceField.LEAD),
                sentence_hash="sha256:" + "f" * 64,
                kind=binding_kind,  # type: ignore[arg-type]
                support_ids=() if kind == "structural" else (entry.support_id,),
                structural_reason="heading" if kind == "structural" else None,
            ),
        ),
    )
    del ResearchContract
    return draft, packet, catalog


def test_style_reuse_keeps_unrelated_chapter_bytes_and_comparison_rechecks_consumers():
    style = plan_targeted_regeneration(target_section="conclusion", feedback_category="repetition")
    assert style["rewrite_sections"] == ("conclusion",)
    assert "method_comparison" in style["reuse_sections"]
    previous = {key: f"bytes:{key}" for key in CANONICAL_SECTION_KEYS}
    assembled = assemble_regenerated_sections(
        previous,
        {"conclusion": "rewritten"},
        style["reuse_sections"],  # type: ignore[arg-type]
    )
    assert assembled["conclusion"] == "rewritten"
    assert assembled["method_comparison"] == previous["method_comparison"]
    comparison = plan_targeted_regeneration(
        target_section="method_comparison",
        feedback_category="accuracy",
    )
    assert set(comparison["rewrite_sections"]) >= {
        "method_comparison",
        "conclusion",
        "decision_path",
    }
    assert comparison["owner_artifact_type"] is ArtifactType.METHOD_ASSESSMENT


@pytest.mark.asyncio
async def test_scope_change_returns_to_plan_mode(engine):
    with Session(engine) as session:
        session.add(
            TaskTable(
                id="scope-task",
                goal="compare methods",
                repo_urls=["https://github.com/owner/repo-a"],
                paper_urls=[],
                output_language="en",
                template="method_selection",
                permissions={},
                status=TaskStatus.REVIEW_REQUIRED.value,
                created_at=NOW,
            )
        )
        session.commit()
        with pytest.raises(ReportV3Error) as caught:
            ReportRegenerationPlanService(session).create(
                "scope-task",
                RegenerationPlanCreate(
                    base_version=1,
                    target_kind="section",
                    target_key="conclusion",
                    feedback="Change the research question and scope",
                    feedback_category="accuracy",
                    idempotency_key="scope-plan-0001",
                ),
            )
        assert caught.value.code == "RESEARCH_REPLAN_REQUIRED"
        assert caught.value.next_action == "review_research_plan"
        task = TaskRepository(session).get("scope-task")
        assert task is not None
        assert task.status is TaskStatus.REPLANNING
        assert _ERROR_NEXT_ACTIONS["FULL_REGENERATION_REQUIRED"] == "review_full_report_regeneration"
        plan_text = (
            Path(__file__).resolve().parents[5]
            / "docs"
            / "superpowers"
            / "plans"
            / "2026-09-23-report-support-contract-v2.md"
        ).read_text(encoding="utf-8")
        start = plan_text.index("**范围出口固定：**")
        section = plan_text[start:plan_text.index("\n\n", start)]
        assert "RESEARCH_REPLAN_REQUIRED" in section
        assert "不能复用旧码暗中改变语义" in section
        assert caught.value.code in section
        assert "FULL_REGENERATION_REQUIRED" not in caught.value.code
        print("PLAN SECTION: " + section)
        print(
            "OBSERVATION: research-scope change returns RESEARCH_REPLAN_REQUIRED and goes back to PlanMode; "
            "FULL_REGENERATION_REQUIRED stays the same-contract full rebuild code"
        )
        from mo_api.models.report_v3 import RegenerateSectionRequest

        with pytest.raises(ReportV3Error) as section_error:
            await ResearchReportRegenerationService(session).regenerate_section(
                "scope-task",
                "conclusion",
                RegenerateSectionRequest(
                    base_version=1,
                    feedback="修改研究范围。",
                    idempotency_key="scope-section-0001",
                ),
            )
        assert section_error.value.code == "RESEARCH_REPLAN_REQUIRED"


def test_legacy_fallback_confirm_is_rejected(engine):
    task_id = "legacy-confirm"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="legacy",
                repo_urls=[],
                paper_urls=[],
                output_language="zh",
                template="research_landscape",
                permissions={},
                status=TaskStatus.REVIEW_REQUIRED.value,
                created_at=NOW,
            )
        )
        session.commit()
        snapshot = ReportSnapshotRepository(session).create_next(
            ReportSnapshot(
                id="legacy-snapshot",
                task_id=task_id,
                version=1,
                report_template="research_landscape",
                artifact_references=[],
                sections=[
                    ReportSectionV3(
                        key=key,  # type: ignore[arg-type]
                        title=key,
                        markdown="legacy",
                        primary_artifact_type=ArtifactType.DECISION_MEMO,
                    )
                    for key in CANONICAL_SECTION_KEYS
                ],
                markdown="legacy",
                status=ReportSnapshotStatus.DRAFT,
                provenance=ReportSnapshotProvenance(
                    renderer_name="legacy",
                    renderer_version="1",
                    source_fingerprint="sha256:legacy",
                ),
                created_at=NOW,
                reader_ready=False,
                quality_evaluation_id="legacy-eval",
            )
        )
        ReportQualityEvaluationRepository(session).add(
            ReportQualityEvaluation(
                id="legacy-eval",
                snapshot_id=snapshot.id,
                task_id=task_id,
                evaluator_version="deterministic-v1",
                deterministic_gate_passed=False,
                dimensions=[
                    QualityDimensionResult(dimension=dimension, score=0)
                    for dimension in QualityDimension
                ],
                aggregate_score=0,
                created_at=NOW,
            )
        )
        session.commit()
        with pytest.raises(ReportV3Error) as caught:
            ReportService(session).confirm_report(task_id, snapshot_version=1)
        assert caught.value.code == "QUALITY_GATE_BLOCKED"
    print("OBSERVATION: legacy fallback confirm is rejected")


def test_unknown_reader_contract_cannot_be_confirmed(engine):
    task_id = "unknown-contract"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="unknown",
                repo_urls=[],
                paper_urls=[],
                output_language="zh",
                template="research_landscape",
                permissions={},
                status=TaskStatus.REVIEW_REQUIRED.value,
                created_at=NOW,
            )
        )
        session.commit()
        ReportSnapshotRepository(session).create_next(
            ReportSnapshot(
                id="unknown-snapshot",
                task_id=task_id,
                version=1,
                report_template="research_landscape",
                artifact_references=[],
                sections=[],
                markdown="",
                status=ReportSnapshotStatus.DRAFT,
                provenance=ReportSnapshotProvenance(
                    renderer_name="v2",
                    renderer_version="1",
                    source_fingerprint="sha256:unknown",
                ),
                created_at=NOW,
                reader_ready=True,
                reader_contract_version="reader-support-v9",
            )
        )
        session.commit()
        with pytest.raises(ReportV3Error) as caught:
            ReportService(session).confirm_report(task_id, snapshot_version=1)
        assert caught.value.code == "UNKNOWN_READER_CONTRACT"


def test_same_id_evidence_text_change_is_not_reused_as_frozen_historical_body(engine):
    task_id = "frozen-evidence"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="history",
                repo_urls=[],
                paper_urls=[],
                output_language="en",
                template="method_selection",
                permissions={},
                status=TaskStatus.REVIEW_REQUIRED.value,
                created_at=NOW,
            )
        )
        evidence = EvidenceItem(
            id="e-hist",
            task_id=task_id,
            source_type=SourceType.REPO_FILE,
            source_uri="https://github.com/owner/repo-a",
            quote_or_summary="original frozen quote",
            strength=EvidenceStrength.STRONG,
            created_at=NOW,
        )
        EvidenceRepository(session).create(evidence)
        from mo_api.models.evidence import ReportClaim
        from mo_api.models.research_artifact import ArtifactProvenance, AuthoringSource, ResearchBriefPayload
        from mo_api.models.report_v3 import ArtifactReference
        from mo_api.storage.research_artifact_repository import ArtifactCandidate, ResearchArtifactRepository

        artifact = ResearchArtifactRepository(session).create_next(
            ArtifactCandidate(
                task_id=task_id,
                artifact_type=ArtifactType.RESEARCH_BRIEF,
                payload=ResearchBriefPayload(
                    research_question="history",
                    objectives=[],
                    scope=[],
                    assumptions=[],
                    constraints=[],
                    inclusion_criteria=[],
                    exclusion_criteria=[],
                    success_criteria=[],
                    unknowns=[],
                ),
                claims=[
                    ReportClaim(
                        id="claim-hist",
                        claim="original",
                        label="fact",
                        evidence_ids=["e-hist"],
                    )
                ],
                evidence_ids=["e-hist"],
                provenance=ArtifactProvenance(
                    builder_name="test",
                    builder_version="1",
                    authoring_source=AuthoringSource.DETERMINISTIC_BUILDER,
                    source_fingerprint="sha256:hist",
                    generation_reason="test",
                ),
                created_at=NOW,
            )
        )
        before = len(session.exec(select(ReportSnapshotTable)).all())
        ReportSnapshotRepository(session).create_next(
            ReportSnapshot(
                id="frozen-snapshot",
                task_id=task_id,
                version=1,
                report_template="method_selection",
                artifact_references=[
                    ArtifactReference(
                        artifact_type=ArtifactType.RESEARCH_BRIEF,
                        artifact_id=artifact.id,
                        version=artifact.version,
                    )
                ],
                sections=[],
                markdown="frozen",
                status=ReportSnapshotStatus.DRAFT,
                provenance=ReportSnapshotProvenance(
                    renderer_name="v2",
                    renderer_version="1",
                    source_fingerprint="sha256:frozen",
                ),
                created_at=NOW,
                support_manifest={
                    "evidence": [{"id": "e-hist", "quote_or_summary": "original frozen quote"}]
                },
                reader_contract_version="reader-support-v2",
            )
        )
        session.commit()
        stored = EvidenceRepository(session).list_by_task(task_id)[0]
        EvidenceRepository(session).create(
            stored.model_copy(update={"quote_or_summary": "current mutated quote"})
        ) if False else None
        from mo_api.storage.tables import EvidenceTable

        row = session.get(EvidenceTable, "e-hist")
        assert row is not None
        data = dict(row.evidence_data)
        data["quote_or_summary"] = "current mutated quote"
        row.evidence_data = data
        session.add(row)
        session.commit()
        history = ReportEvidenceIndexService(session).get(task_id, 1)
        assert history.items[0].excerpt == "original frozen quote"
        assert "current mutated quote" not in history.items[0].excerpt
        after = len(session.exec(select(ReportSnapshotTable)).all())
        ReportSnapshotRepository(session).get_version(task_id, 1)
        assert len(session.exec(select(ReportSnapshotTable)).all()) == after
        assert after == before + 1
    print("OBSERVATION: a same-id evidence text change is not reused as the frozen historical body")


def test_direct_executing_to_waiting_approval_stays_illegal():
    assert can_transition(TaskStatus.EXECUTING, TaskStatus.WAITING_USER_APPROVAL) is False


@pytest.mark.asyncio
async def test_approval_leaves_status_plan_approved_and_zero_model_calls_until_execute(
    engine, monkeypatch
):
    calls: list[str] = []

    async def _blocked(*args, **kwargs):
        calls.append("model")
        return "{}"

    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.ModelGateway.complete",
        _blocked,
    )
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    task_id = "recovery-task"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="recover",
                repo_urls=["https://github.com/owner/repo-a"],
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.EXECUTING.value,
                created_at=NOW,
            )
        )
        session.commit()
        service = ReportRecoveryService(session)
        interrupt_id = service.open_wait(
            task_id,
            plan_version=1,
            manifest_fingerprint="sha256:" + "a" * 64,
        )
        decision = service.decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=interrupt_id,
                idempotency_key="recovery-approve-0001",
                expected_plan_version=1,
                expected_manifest_fingerprint="sha256:" + "a" * 64,
                action="approve_retry",
                approved_budget=ApprovedBudget(
                    max_logical_calls=2,
                    max_transport_attempts=2,
                    max_wall_seconds=240,
                ),
                acknowledge_possible_duplicate_charge=True,
            ),
        )
        assert decision.task_status == "PLAN_APPROVED"
        assert decision.requires_explicit_execute is True
        assert calls == []
        print("OBSERVATION: approval leaves status PLAN_APPROVED and zero model calls until execute")
        repeated = service.decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=interrupt_id,
                idempotency_key="recovery-approve-0001",
                expected_plan_version=1,
                expected_manifest_fingerprint="sha256:" + "a" * 64,
                action="approve_retry",
                approved_budget=ApprovedBudget(
                    max_logical_calls=2,
                    max_transport_attempts=2,
                    max_wall_seconds=240,
                ),
                acknowledge_possible_duplicate_charge=True,
            ),
        )
        assert repeated.request_id == decision.request_id
        with pytest.raises(ReportRecoveryError):
            service.decide(
                task_id,
                ReportRecoveryRequest(
                    interrupt_id=interrupt_id,
                    idempotency_key="recovery-approve-0001",
                    expected_plan_version=1,
                    expected_manifest_fingerprint="sha256:" + "b" * 64,
                    action="approve_retry",
                    approved_budget=ApprovedBudget(
                        max_logical_calls=1,
                        max_transport_attempts=1,
                        max_wall_seconds=30,
                    ),
                    acknowledge_possible_duplicate_charge=True,
                ),
            )
    from mo_api.services.event_bus import EventBus

    executor = ExecutionService(EventBus())
    status = await executor.start(
        task_id,
        __import__(
            "mo_api.models.report_recovery", fromlist=["ExecuteStartRequest"]
        ).ExecuteStartRequest(
            idempotency_key="recovery-execute-0001",
            expected_plan_version=1,
            interrupt_id=interrupt_id,
            expected_input_fingerprint="sha256:" + "a" * 64,
        ),
    )
    assert status is TaskStatus.EXECUTING
    assert executor._resumed_report_boundaries == [task_id]
    assert executor._last_report_resume is not None
    assert executor._last_report_resume["kind"] == "report_recovery"
    assert "approved" not in executor._last_report_resume
    assert calls == []


@pytest.mark.asyncio
async def test_step_approval_cannot_approve_report_recovery(engine, monkeypatch):
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    task_id = "step-cannot-approve"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="wait",
                repo_urls=[],
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.EXECUTING.value,
                created_at=NOW,
            )
        )
        session.commit()
        interrupt_id = ReportRecoveryService(session).open_wait(
            task_id,
            plan_version=1,
            manifest_fingerprint="sha256:" + "c" * 64,
        )
        pending = PendingInterruptRepository(session).get_by_id(interrupt_id)
        assert pending is not None
        assert pending.kind is InterruptKind.REPORT_RECOVERY
    from mo_api.services.event_bus import EventBus

    executor = ExecutionService(EventBus())
    with pytest.raises(ExecutionConflictError):
        await executor.approve_step(task_id, "report_writer", True)


def test_stuck_evidence_id_failure_opens_recovery_without_starting(engine):
    from datetime import timedelta

    from mo_api.storage.tables import ExecutionBoundaryTable, ResearchGenerationOperationTable

    task_id = "evidence-id-stuck"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="compare",
                repo_urls=[],
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.EXECUTING.value,
                created_at=NOW,
            )
        )
        session.add(
            ResearchGenerationOperationTable(
                operation_key=f"{task_id}:report",
                task_id=task_id,
                owner="reader-pipeline",
                target_kind="report",
                target_key="full",
                input_fingerprint="sha256:stuck",
                status="needs_review",
                started_at=NOW - timedelta(minutes=5),
                completed_at=NOW,
                error_summary="AttributeError: 'EvidenceItem' object has no attribute 'evidence_id'",
            )
        )
        session.commit()
        interrupt_id = ReportRecoveryService(session).open_stuck_evidence_recovery(task_id)
        pending = PendingInterruptRepository(session).get_active(task_id)
        boundary = session.get(ExecutionBoundaryTable, interrupt_id)
        task = TaskRepository(session).get(task_id)
    assert interrupt_id
    assert pending is not None and pending.kind is InterruptKind.REPORT_RECOVERY
    assert pending.status is InterruptStatus.WAITING_USER
    assert boundary is not None and boundary.failure_code == "MODEL_RETRYABLE_FAILURE"
    assert boundary.failure_data["request_state"] == "not_sent"
    assert task is not None and task.status is TaskStatus.WAITING_USER_APPROVAL
    with Session(engine) as session:
        again = ReportRecoveryService(session).open_stuck_evidence_recovery(task_id)
    assert again is None


def test_failed_task_without_interrupt_is_not_revived(engine):
    task_id = "failed-old"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="failed",
                repo_urls=[],
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.FAILED.value,
                created_at=NOW,
            )
        )
        session.commit()
        with pytest.raises(ReportRecoveryError) as caught:
            ReportRecoveryService(session).decide(
                task_id,
                ReportRecoveryRequest(
                    interrupt_id="missing",
                    idempotency_key="failed-recovery-01",
                    expected_plan_version=1,
                    expected_manifest_fingerprint="sha256:" + "d" * 64,
                    action="approve_retry",
                    approved_budget=ApprovedBudget(
                        max_logical_calls=1,
                        max_transport_attempts=1,
                        max_wall_seconds=30,
                    ),
                    acknowledge_possible_duplicate_charge=True,
                ),
            )
        assert caught.value.status_code == 409
        assert TaskRepository(session).get(task_id).status is TaskStatus.FAILED


def test_unknown_outcome_and_version_bump_do_not_authorize_payment():
    failure = classify_transport_failure(stage_name="outline_candidate", request_state="unknown")
    assert failure.code == "MODEL_OUTCOME_UNKNOWN"
    assert should_automatically_resend(failure) is False
    assert version_bump_authorizes_paid_call(
        previous_request_state="unknown",
        version_changed=True,
    ) is False


def test_parallel_reservations_never_exceed_budget(engine):
    granted = reserve_concurrently(
        engine,
        operation_key="budget-op",
        requests=8,
        remaining=3,
    )
    assert sum(granted) == 3


def test_interrupt_kind_report_recovery_is_not_step_approval():
    from mo_api.services.execution_service import interrupt_kind_from_payload

    assert interrupt_kind_from_payload({"kind": "report_recovery"}).value == "report_recovery"
    assert interrupt_kind_from_payload({}).value == "step_approval"
    with pytest.raises(ExecutionConflictError):
        interrupt_kind_from_payload({"kind": "mystery"})


@pytest.mark.asyncio
async def test_generate_persists_manifest_and_confirm_uses_resolver(engine, monkeypatch):
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
        stored = ReportSnapshotRepository(session).get_by_id(snapshot.id)
        assert stored is not None
        manifest = stored.support_manifest or {}
        assert isinstance(manifest.get("catalog"), dict)
        assert manifest["catalog"]["entries"]
        assert manifest["binding_issues"] == []
        assert manifest["packets"]
        experiment = next(
            item
            for item in manifest["resolved_packets"]
            if item["section_key"] == "experiment_plan"
        )
        assert experiment["support_ids"]
        assert stored.reader_contract_version == "reader-support-v2"
        assert stored.narrative_workflow_version == "reader-support-v2"
        catalog = dict(manifest["catalog"])
        bad = dict(catalog["entries"][0])
        bad["support_id"] = "bad-assertion"
        bad["kind"] = "claim"
        bad["label"] = "fact"
        bad["allowed_uses"] = ["assertion"]
        bad["evidence_refs"] = []
        bad["text"] = "unsupported assertion"
        catalog["entries"] = [*catalog["entries"], bad]
        manifest = dict(manifest)
        manifest["catalog"] = catalog
        row = session.get(ReportSnapshotTable, stored.id)
        assert row is not None
        row.support_manifest = manifest
        session.add(row)
        task = session.get(TaskTable, "t1")
        assert task is not None
        task.status = TaskStatus.REVIEW_REQUIRED.value
        session.add(task)
        session.commit()
        with pytest.raises(ReportV3Error) as caught:
            ReportService(session).confirm_report("t1", snapshot_version=stored.version)
        assert caught.value.code == "EVIDENCE_REFERENCE_INVALID"
        assert stages.call_counts["outline"] >= 1


@pytest.mark.asyncio
async def test_resume_follows_persisted_operation_mode(engine, monkeypatch):
    from mo_api.models.research_artifact import ArtifactType
    from mo_api.storage.tables import ReportGenerationOperationTable

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        session.add(
            ReportGenerationOperationTable(
                operation_key="t1:reader-ready:test",
                task_id="t1",
                owner_id="reader-pipeline",
                status="running",
                started_at=NOW,
                reader_contract_version="legacy",
            )
        )
        session.commit()
        pipeline = _pipeline(session, stages)
        source = pipeline.artifacts[ArtifactType.EVIDENCE_MAP].claims[0]
        artifacts = dict(pipeline.artifacts)
        artifacts[ArtifactType.DECISION_MEMO] = artifacts[ArtifactType.DECISION_MEMO].model_copy(
            update={"claims": [source.model_copy(update={"claim": source.claim + " changed"})]}
        )
        pipeline.artifacts = artifacts
        await pipeline.generate("t1")
    assert stages.call_counts["outline"] >= 1

    stored_v2 = FakeStages()
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "legacy",
    )
    with Session(engine) as session:
        session.add(
            ReportGenerationOperationTable(
                operation_key="t1:reader-ready:stored-v2",
                task_id="t1",
                owner_id="reader-pipeline",
                status="running",
                started_at=NOW,
                reader_contract_version="v2",
            )
        )
        session.commit()
        pipeline = _pipeline(session, stored_v2, operation_key="t1:reader-ready:stored-v2")
        source = pipeline.artifacts[ArtifactType.EVIDENCE_MAP].claims[0]
        artifacts = dict(pipeline.artifacts)
        artifacts[ArtifactType.DECISION_MEMO] = artifacts[ArtifactType.DECISION_MEMO].model_copy(
            update={"claims": [source.model_copy(update={"claim": source.claim + " changed"})]}
        )
        pipeline.artifacts = artifacts
        with pytest.raises(Exception):
            await pipeline.generate("t1")
    assert stored_v2.call_counts["outline"] == 0


@pytest.mark.asyncio
async def test_paid_attempt_reserves_and_does_not_resend_unknown(engine):
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.storage.tables import ReportCallReservationTable

    class _NotSent(RuntimeError):
        request_state = "not_sent"

    class _Unknown(RuntimeError):
        request_state = "unknown"

    class _NotSentStages(FakeStages):
        async def plan_outline(self, context, artifact_summaries):
            self._called("outline")
            raise _NotSent("provider was not contacted")

    class _UnknownStages(FakeStages):
        async def plan_outline(self, context, artifact_summaries):
            self._called("outline")
            raise _Unknown("provider outcome was not recorded")

    not_sent = _NotSentStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        not_sent_pipeline = _pipeline(session, not_sent, operation_key="t1:not-sent")
        with pytest.raises(ReaderReportPipelineError, match="MODEL_RETRYABLE_FAILURE") as caught:
            await not_sent_pipeline.generate("t1")
        assert "MODEL_OUTCOME_UNKNOWN" not in str(caught.value)
        assert not_sent.call_counts["outline"] == 1
        with pytest.raises(ReaderReportPipelineError, match="MODEL_RETRYABLE_FAILURE"):
            await not_sent_pipeline.generate("t1")
        assert not_sent.call_counts["outline"] == 2

    unknown = _UnknownStages()
    with Session(engine) as session:
        pipeline = _pipeline(session, unknown, operation_key="t1:unknown")
        with pytest.raises(ReaderReportPipelineError, match="MODEL_OUTCOME_UNKNOWN"):
            await pipeline.generate("t1")
        assert unknown.call_counts["outline"] == 1
        reservations = session.exec(select(ReportCallReservationTable)).all()
        assert any(row.state == "unknown" for row in reservations)
        with pytest.raises(ReaderReportPipelineError, match="requires review"):
            await pipeline.generate("t1")
        assert unknown.call_counts["outline"] == 1


@pytest.mark.asyncio
async def test_generate_blocks_structural_numeric_sentence(engine, monkeypatch):
    from mo_api.models.reader_report import (
        NarrativeSentence,
        NarrativeSentenceField,
        NarrativeSentenceKind,
        NarrativeSentenceLocation,
    )
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.tests.unit.test_reader_report_pipeline import _draft

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )

    class _StructuralStages(FakeStages):
        async def write_section(self, outline, packet, *, revision=None):
            self._called(f"section:{packet.section_key}")
            draft = _draft(packet.section_key)
            if packet.section_key == "experiment_plan":
                draft.lead = "准确率提升 12%"
                draft.sentence_annotations = [
                    NarrativeSentence(
                        location=NarrativeSentenceLocation(field=NarrativeSentenceField.LEAD),
                        text="准确率提升 12%",
                        kind=NarrativeSentenceKind.TRANSITION,
                    )
                ]
            return draft

    stages = _StructuralStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        with pytest.raises(ReaderReportPipelineError, match="ASSERTION_KIND_MISMATCH") as caught:
            await pipeline.generate("t1")
        assert caught.value.failure_code == "ASSERTION_KIND_MISMATCH"
    assert stages.call_counts["section:experiment_plan"] == 1
    assert stages.call_counts["grounding"] == 0


@pytest.mark.asyncio
async def test_generate_blocks_completed_proposal_joined_from_claim_anchor(engine, monkeypatch):
    from mo_api.models.enums import ClaimLabel
    from mo_api.models.reader_report import (
        NarrativeClaimAnchor,
        NarrativeSentence,
        NarrativeSentenceField,
        NarrativeSentenceKind,
        NarrativeSentenceLocation,
        NarrativeSupportRelationship,
    )
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.services.reader_report_prompts import _allowed_anchor_catalog
    from mo_api.tests.unit.test_reader_report_pipeline import _draft

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )

    class _ProposalStages(FakeStages):
        def __init__(self) -> None:
            super().__init__()
            self.catalog: list[dict[str, object]] = []
            self.claim_id: str | None = None
            self.support_id: str | None = None

        async def write_section(self, outline, packet, *, revision=None):
            self._called(f"section:{packet.section_key}")
            if packet.section_key == "experiment_plan":
                self.catalog = _allowed_anchor_catalog(packet)
                entry = next(
                    item
                    for item in packet.selected_support_entries
                    if item.claim_id and item.claim_id != item.support_id
                )
                self.claim_id = entry.claim_id
                self.support_id = entry.support_id
                evidence_ids = [ref.evidence_id for ref in entry.evidence_refs]
                label = entry.label or ClaimLabel.PENDING
                draft = _draft(packet.section_key)
                draft.lead = "已经验证方案优于基线。"
                location = NarrativeSentenceLocation(field=NarrativeSentenceField.LEAD)
                draft.sentence_annotations = [
                    NarrativeSentence(
                        location=location,
                        text="已经验证方案优于基线。",
                        kind=NarrativeSentenceKind.PROPOSAL,
                    )
                ]
                draft.claim_anchors = [
                    NarrativeClaimAnchor(
                        location=location,
                        claim_id=entry.claim_id,
                        evidence_ids=evidence_ids,
                        label=label,
                        relationship=NarrativeSupportRelationship.SUPPORT,
                    )
                ]
                return draft
            return _draft(packet.section_key)

    stages = _ProposalStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        with pytest.raises(
            ReaderReportPipelineError,
            match="PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED",
        ) as caught:
            await pipeline.generate("t1")
        assert caught.value.failure_code == "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED"
    assert stages.claim_id
    assert stages.support_id
    assert stages.claim_id != stages.support_id
    assert any(row.get("claim_id") == stages.support_id for row in stages.catalog)
    assert stages.call_counts["section:experiment_plan"] == 1
    assert stages.call_counts["grounding"] == 0


@pytest.mark.asyncio
async def test_generate_accepts_teaching_heading_without_claim_anchor(engine, monkeypatch):
    from mo_api.models.reader_report import (
        NarrativeSentence,
        NarrativeSentenceField,
        NarrativeSentenceKind,
        NarrativeSentenceLocation,
    )
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.tests.unit.test_reader_report_pipeline import _draft

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )

    class _HeadingStages(FakeStages):
        async def write_section(self, outline, packet, *, revision=None):
            self._called(f"section:{packet.section_key}")
            draft = _draft(packet.section_key)
            if packet.section_key == "experiment_plan":
                draft.title = "实验计划"
                draft.teaching_examples = ["用一个对照说明取舍"]
                draft.sentence_annotations = [
                    NarrativeSentence(
                        location=NarrativeSentenceLocation(field=NarrativeSentenceField.TITLE),
                        text="实验计划",
                        kind=NarrativeSentenceKind.TEACHING,
                    ),
                    NarrativeSentence(
                        location=NarrativeSentenceLocation(
                            field=NarrativeSentenceField.TEACHING_EXAMPLE,
                            item_index=0,
                        ),
                        text="用一个对照说明取舍",
                        kind=NarrativeSentenceKind.TEACHING,
                    ),
                ]
            return draft

    stages = _HeadingStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
    assert snapshot.id
    assert stages.call_counts["section:experiment_plan"] == 1
    assert stages.call_counts["grounding"] >= 1

    class _NumericHeadingStages(FakeStages):
        async def write_section(self, outline, packet, *, revision=None):
            self._called(f"section:{packet.section_key}")
            draft = _draft(packet.section_key)
            if packet.section_key == "experiment_plan":
                draft.title = "准确率提升 12%"
                draft.sentence_annotations = [
                    NarrativeSentence(
                        location=NarrativeSentenceLocation(field=NarrativeSentenceField.TITLE),
                        text="准确率提升 12%",
                        kind=NarrativeSentenceKind.TEACHING,
                    )
                ]
            return draft

    numeric = _NumericHeadingStages()
    with Session(engine) as session:
        _seed_approved_context(session, task_id="t-heading")
        with pytest.raises(ReaderReportPipelineError, match="ASSERTION_KIND_MISMATCH"):
            await _pipeline(
                session,
                numeric,
                task_id="t-heading",
                operation_key="t-heading:reader-ready:test",
            ).generate("t-heading")
    assert numeric.call_counts["grounding"] == 0

    class _RunSuccessHeadingStages(FakeStages):
        async def write_section(self, outline, packet, *, revision=None):
            self._called(f"section:{packet.section_key}")
            draft = _draft(packet.section_key)
            if packet.section_key == "experiment_plan":
                draft.title = "已经验证成功"
                draft.teaching_examples = ["已复现成功。"]
                draft.sentence_annotations = [
                    NarrativeSentence(
                        location=NarrativeSentenceLocation(field=NarrativeSentenceField.TITLE),
                        text="已经验证成功",
                        kind=NarrativeSentenceKind.TEACHING,
                    ),
                    NarrativeSentence(
                        location=NarrativeSentenceLocation(
                            field=NarrativeSentenceField.TEACHING_EXAMPLE,
                            item_index=0,
                        ),
                        text="已复现成功。",
                        kind=NarrativeSentenceKind.TEACHING,
                    ),
                ]
            return draft

    run_success = _RunSuccessHeadingStages()
    with Session(engine) as session:
        _seed_approved_context(session, task_id="t-run-success")
        with pytest.raises(ReaderReportPipelineError, match="ASSERTION_KIND_MISMATCH"):
            await _pipeline(
                session,
                run_success,
                task_id="t-run-success",
                operation_key="t-run-success:reader-ready:test",
            ).generate("t-run-success")
    assert run_success.call_counts["grounding"] == 0


def test_teaching_heading_passes_production_anchor_gates():
    from mo_api.models.enums import ClaimLabel
    from mo_api.models.reader_report import (
        NarrativeClaimAnchor,
        NarrativeSentence,
        NarrativeSentenceField,
        NarrativeSentenceKind,
        NarrativeSupportRelationship,
    )
    from mo_api.services.reader_report_validation import (
        ReaderReportValidator,
        bind_narrative_draft_fingerprints,
        iter_narrative_sentences,
    )
    from mo_api.tests.unit.test_reader_report_pipeline import _draft

    draft = _draft("experiment_plan")
    draft.title = "实验计划"
    draft.teaching_examples = ["用一个对照说明取舍"]
    heading_fields = {
        NarrativeSentenceField.TITLE,
        NarrativeSentenceField.TEACHING_EXAMPLE,
    }
    annotations = []
    anchors = []
    for location, text in iter_narrative_sentences(draft):
        kind = (
            NarrativeSentenceKind.TEACHING
            if location.field in heading_fields
            else NarrativeSentenceKind.CLAIM
        )
        annotations.append(NarrativeSentence(location=location, text=text, kind=kind))
        if location.field not in heading_fields:
            anchors.append(
                NarrativeClaimAnchor(
                    location=location,
                    claim_id="source-e1",
                    evidence_ids=["e1"],
                    label=ClaimLabel.FACT,
                    relationship=NarrativeSupportRelationship.SUPPORT,
                )
            )
    draft.sentence_annotations = annotations
    draft.claim_anchors = anchors

    bound = bind_narrative_draft_fingerprints(draft)
    issues = ReaderReportValidator._validate_sentence_contract(
        stage_name="drafts",
        drafts=[bound],
    )
    assert issues == []
    assert not any(anchor.location.field in heading_fields for anchor in bound.claim_anchors)

    factual = bound.model_copy(deep=True)
    factual.claim_anchors = [
        anchor
        for anchor in factual.claim_anchors
        if anchor.location is None or anchor.location.field is not NarrativeSentenceField.LEAD
    ]
    with pytest.raises(ValueError, match="every narrative sentence requires an evidence anchor"):
        bind_narrative_draft_fingerprints(factual)

    for text in ("已经验证成功。", "已复现成功。"):
        checked, packet, catalog = _binding_case(text, "structural")
        codes = {item.code for item in validate_bindings(checked, packet, catalog)}
        assert "ASSERTION_KIND_MISMATCH" in codes


@pytest.mark.asyncio
async def test_generate_raises_outline_issues_before_section_writes(engine, monkeypatch):
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.tests.unit.test_reader_report_pipeline import _outline

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )

    class _SynonymStages(FakeStages):
        async def plan_outline(self, context, artifact_summaries):
            self._called("outline")
            usable_claim_ids = [
                claim["id"]
                for artifact in artifact_summaries
                for claim in artifact.get("claims", [])
                if claim.get("label") != "pending"
                and claim.get("evidence_ids")
                and claim.get("id")
            ]
            outline = _outline("en", required_claim_ids=usable_claim_ids[:1])
            plans = list(outline.chapter_plans)
            shared = "Teach the shared mechanism"
            plans[0] = plans[0].model_copy(update={"purpose": shared})
            plans[1] = plans[1].model_copy(
                update={
                    "purpose": shared,
                    "questions": ["Which limit stays visible in this chapter?"],
                }
            )
            return outline.model_copy(update={"chapter_plans": plans})

    stages = _SynonymStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        with pytest.raises(ReaderReportPipelineError, match="TEACHING_SYNONYM") as caught:
            await _pipeline(session, stages).generate("t1")
        assert caught.value.failure_code == "TEACHING_SYNONYM"
    assert stages.call_counts["outline"] >= 1
    assert stages.call_counts["section:experiment_plan"] == 0
    assert stages.call_counts["grounding"] == 0


@pytest.mark.asyncio
async def test_preflight_failure_is_not_an_unknown_paid_retry(engine, monkeypatch):
    from unittest.mock import AsyncMock

    from mo_api.models.research_artifact import ArtifactType
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.services.report_recovery_service import ReportRecoveryService
    from mo_api.storage.tables import ExecutionBoundaryTable
    from mo_api.workflows.nodes import report_writer as report_writer_module

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        source = pipeline.artifacts[ArtifactType.EVIDENCE_MAP].claims[0]
        artifacts = dict(pipeline.artifacts)
        artifacts[ArtifactType.DECISION_MEMO] = artifacts[ArtifactType.DECISION_MEMO].model_copy(
            update={"claims": [source.model_copy(update={"claim": source.claim + " changed"})]}
        )
        pipeline.artifacts = artifacts
        with pytest.raises(ReaderReportPipelineError) as generated:
            await pipeline.generate("t1")
        assert generated.value.failure_code == "SUPPORT_PLAN_INVALID"
        assert "MODEL_OUTCOME_UNKNOWN" not in str(generated.value)
        assert stages.call_counts["outline"] == 0
        preflight_error = generated.value

    monkeypatch.setattr(report_writer_module, "get_context", lambda task_id: object())
    monkeypatch.setattr(report_writer_module, "maybe_skip_node", AsyncMock(return_value=False))
    monkeypatch.setattr(report_writer_module, "publish_node_event", AsyncMock())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    monkeypatch.setattr(
        report_writer_module.ResearchReportOrchestrationService,
        "generate_for_workflow",
        AsyncMock(side_effect=preflight_error),
    )
    task_id = "preflight-recovery"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="preflight",
                repo_urls=["https://github.com/owner/repo-a"],
                paper_urls=[],
                output_language="en",
                template="method_selection",
                permissions={"allow_repo_clone": True},
                status=TaskStatus.EXECUTING.value,
                created_at=NOW,
            )
        )
        session.commit()
    with pytest.raises(Exception):
        await report_writer_module.report_writer({"task_id": task_id})
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).get_active(task_id)
        assert pending is not None
        boundary = session.get(ExecutionBoundaryTable, pending.id)
        assert boundary is not None
        assert boundary.failure_code == "SUPPORT_PLAN_INVALID"
        assert boundary.failure_code != "MODEL_OUTCOME_UNKNOWN"
        decision = ReportRecoveryService(session).decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=pending.id,
                idempotency_key="preflight-approve-01",
                expected_plan_version=boundary.plan_version,
                expected_manifest_fingerprint=boundary.input_fingerprint,
                action="approve_retry",
                approved_budget=ApprovedBudget(
                    max_logical_calls=1,
                    max_transport_attempts=1,
                    max_wall_seconds=30,
                ),
                acknowledge_possible_duplicate_charge=False,
            ),
        )
        assert decision.status == "resume_pending"


@pytest.mark.asyncio
async def test_report_writer_opens_recovery_and_startup_needs_intent(engine, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from mo_api.services.event_bus import EventBus
    from mo_api.services.execution_start_intent import record_start_intent
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.workflows.nodes import report_writer as report_writer_module

    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    monkeypatch.setattr(report_writer_module, "get_context", lambda task_id: object())
    monkeypatch.setattr(report_writer_module, "maybe_skip_node", AsyncMock(return_value=False))
    monkeypatch.setattr(report_writer_module, "publish_node_event", AsyncMock())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    monkeypatch.setattr(
        report_writer_module.ResearchReportOrchestrationService,
        "generate_for_workflow",
        AsyncMock(side_effect=ReaderReportPipelineError("reader narrative needs review")),
    )
    task_id = "writer-recovery"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="recover the report",
                repo_urls=["https://github.com/owner/repo-a"],
                paper_urls=[],
                output_language="en",
                template="method_selection",
                permissions={"allow_repo_clone": True},
                status=TaskStatus.EXECUTING.value,
                created_at=NOW,
            )
        )
        session.commit()
    with pytest.raises(Exception):
        await report_writer_module.report_writer({"task_id": task_id})
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).get_active(task_id)
        task = TaskRepository(session).get(task_id)
        assert pending is not None
        assert pending.kind is InterruptKind.REPORT_RECOVERY
        assert task is not None
        assert task.status is TaskStatus.WAITING_USER_APPROVAL
        PendingInterruptRepository(session).mark_resume_pending(pending.id)
        TaskRepository(session).update_status(task_id, TaskStatus.EXECUTING)
        interrupt_id = pending.id

    executor = ExecutionService(EventBus())
    scheduled = await executor.reconcile_startup()
    assert task_id not in scheduled

    class _Checkpoint:
        def __init__(self) -> None:
            self.values = {"goal": "recover the report"}
            self.next = ("report_writer",)

    class _Graph:
        async def aget_state(self, config):
            return _Checkpoint()

        async def astream(self, *args, **kwargs):
            if False:
                yield {}
            return

    async def _graph():
        return _Graph()

    calls: list[str] = []
    original_schedule = ExecutionService._schedule_report_recovery

    def _schedule(self, scheduled_task_id, start_request):
        calls.append(scheduled_task_id)
        assert start_request.idempotency_key == "writer-recovery-execute"

    monkeypatch.setattr(ExecutionService, "_schedule_report_recovery", _schedule)
    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=1,
            interrupt_id=interrupt_id,
            input_fingerprint="sha256:boundary",
            idempotency_key="writer-recovery-execute",
        )
    scheduled = await executor.reconcile_startup()
    assert calls == [task_id]
    assert task_id in scheduled

    monkeypatch.setattr(ExecutionService, "_schedule_report_recovery", original_schedule)
    empty = SimpleNamespace(values={}, next=())

    class _EmptyGraph:
        async def aget_state(self, config):
            return empty

    async def _empty_graph():
        return _EmptyGraph()

    monkeypatch.setattr(
        "mo_api.services.execution_service.ensure_execute_graph",
        _empty_graph,
    )
    executor._schedule_report_recovery(
        task_id,
        type("Start", (), {
            "idempotency_key": "writer-recovery-execute",
        })(),
    )
    with pytest.raises(ExecutionConflictError, match="no durable execution checkpoint"):
        await executor._background_tasks[task_id]
    with Session(engine) as session:
        still = PendingInterruptRepository(session).get_active(task_id)
        assert still is not None
        assert still.status is InterruptStatus.RESUME_PENDING


@pytest.mark.asyncio
async def test_scope_change_resume_recomputes_inputs_or_waits(engine, monkeypatch):
    from types import SimpleNamespace

    from mo_api.models.plan import Plan
    from mo_api.services.event_bus import EventBus
    from mo_api.services.execution_start_intent import record_start_intent
    from mo_api.storage.tables import PlanTable

    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    task_id = "scope-resume"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="new research goal",
                repo_urls=["https://github.com/owner/repo-b"],
                paper_urls=[],
                output_language="en",
                template="method_selection",
                permissions={"allow_repo_clone": True},
                status=TaskStatus.EXECUTING.value,
                created_at=NOW,
            )
        )
        session.commit()
        pending = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="replan_gate",
            kind=InterruptKind.REPLAN,
            reason="scope changed",
            required_action="approve the new plan",
            risk="medium",
            idempotency_key="scope-resume-interrupt",
            status=InterruptStatus.RESUME_PENDING,
        )
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=1,
            interrupt_id=pending.id,
            input_fingerprint="sha256:scope",
            idempotency_key="scope-resume-execute",
        )
    executor = ExecutionService(EventBus())
    launched: list[str] = []
    monkeypatch.setattr(
        ExecutionService,
        "_launch_owned_run",
        lambda self, task_id, resume=False: launched.append(task_id),
    )

    async def _unexpected_graph():
        raise AssertionError("resume launched without a plan")

    monkeypatch.setattr(
        "mo_api.services.execution_service.ensure_execute_graph",
        _unexpected_graph,
    )
    await executor.resume_after_replan(task_id)
    assert launched == []

    updates: list[dict] = []

    class _Graph:
        async def aget_state(self, config):
            return SimpleNamespace(
                values={
                    "goal": "old research goal",
                    "repo_urls": ["https://github.com/owner/repo-a"],
                    "paper_urls": [],
                    "template": "research_landscape",
                },
                next=("code_understanding",),
            )

        async def aupdate_state(self, config, values, as_node=None):
            updates.append({"values": values, "as_node": as_node})

    async def _graph():
        return _Graph()

    monkeypatch.setattr(
        "mo_api.services.execution_service.ensure_execute_graph",
        _graph,
    )
    with Session(engine) as session:
        plan = Plan(
            id="plan-scope",
            task_id=task_id,
            task_summary="Compare the approved research object",
            confirmed_context=["https://github.com/owner/repo-b"],
        )
        session.add(
            PlanTable(
                id=plan.id,
                task_id=task_id,
                version=1,
                thread_id=f"{task_id}:v1",
                plan_data=plan.model_dump(mode="json"),
                approved=True,
                created_at=NOW,
            )
        )
        session.commit()
    await executor.resume_after_replan(task_id)
    assert launched == [task_id]
    assert updates[0]["values"]["goal"] == "new research goal"
    assert updates[0]["values"]["repo_urls"] == ["https://github.com/owner/repo-b"]
    assert updates[0]["as_node"] is not None


def test_failure_matrix_does_not_resend_timeout_and_cache_omits_secrets():
    from mo_api.services.report_generation_failure import (
        classify_generation_failure,
        stage_cache_key,
    )
    from mo_api.services.report_reader_mode import POLICY_VERSION

    timeout = classify_generation_failure(
        stage_name="outline_candidate",
        error_code="timeout",
        request_state="not_sent",
    )
    assert timeout.code == "MODEL_OUTCOME_UNKNOWN"
    assert timeout.request_state == "unknown"
    assert should_automatically_resend(timeout) is False
    schema = classify_generation_failure(
        stage_name="section_draft",
        error_code="MODEL_OUTPUT_CONTRACT_INVALID",
        request_state="response_recorded",
    )
    assert schema.code == "MODEL_OUTPUT_CONTRACT_INVALID"
    assert schema.request_state == "response_recorded"
    common = dict(
        task_id="t1",
        plan_version=1,
        stage_name="outline_candidate",
        section_key=None,
        inputs={"goal": "same"},
        logical_route="outline",
        prompt_version="prompt-a",
        profile_id="deepseek-flash",
        contract_fingerprint="sha256:" + "a" * 64,
    )
    original = stage_cache_key(**common)
    assert "sk-" not in original
    assert original == stage_cache_key(**common)
    assert original != stage_cache_key(**{**common, "prompt_version": "prompt-b"})
    assert POLICY_VERSION
    from mo_api.adapters.model_gateway.gateway import _provider_failure

    class TimeoutError(Exception):
        pass

    _kind, code, retryable = _provider_failure(TimeoutError("secret host"))
    assert code == "MODEL_TIMEOUT"
    assert retryable is False


def test_feedback_closure_and_regeneration_claim_are_server_owned(engine):
    depth = plan_targeted_regeneration(target_section="conclusion", feedback_category="depth")
    assert depth["rewrite_sections"] == ("conclusion",)
    assert "decision_path" in depth["revalidate_sections"]
    assert depth["reuse_sections"]
    examples = plan_targeted_regeneration(
        target_section="experiment_plan",
        feedback_category="examples",
        changed_fields=("method_assessment.comparisons",),
    )
    assert set(examples["rewrite_sections"]) >= {"experiment_plan", "method_comparison", "conclusion", "decision_path"}
    unclear = plan_targeted_regeneration(target_section="conclusion", feedback_category=None)
    assert "clarify" in unclear["extra_checks"]
    with Session(engine) as session:
        session.add(
            TaskTable(
                id="plan-claim",
                goal="claim",
                repo_urls=[],
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.REVIEW_REQUIRED.value,
                created_at=NOW,
            )
        )
        session.commit()
        created = ReportRegenerationPlanService(session).create(
            "plan-claim",
            RegenerationPlanCreate(
                base_version=1,
                target_kind="section",
                target_key="conclusion",
                feedback="Tighten the wording.",
                feedback_category="repetition",
                idempotency_key="plan-create-0001",
            ),
        )
        approved = ReportRegenerationPlanService(session).approve(
            "plan-claim",
            created.id,
            __import__(
                "mo_api.models.report_regeneration", fromlist=["RegenerationPlanApprove"]
            ).RegenerationPlanApprove(
                expected_fingerprint=created.fingerprint,
                approved_budget=created.proposed_budget,
                idempotency_key="plan-approve-0001",
            ),
        )
        service = ReportRegenerationPlanService(session)
        first = service.claim_for_execution(
            "plan-claim",
            approved.id,
            fingerprint=approved.fingerprint,
            idempotency_key="execute-0001",
            base_version=1,
        )
        replay = service.claim_for_execution(
            "plan-claim",
            approved.id,
            fingerprint=approved.fingerprint,
            idempotency_key="execute-0001",
            base_version=1,
        )
        assert first.status == "claimed"
        assert replay.claimed_idempotency_key == "execute-0001"
        with pytest.raises(ReportV3Error) as conflict:
            service.claim_for_execution(
                "plan-claim",
                approved.id,
                fingerprint=approved.fingerprint,
                idempotency_key="execute-0002",
                base_version=1,
            )
        assert conflict.value.code == "VERSION_CONFLICT"


def test_recovery_decision_is_stable_across_sessions(engine):
    task_id = "recovery-cas"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="cas",
                repo_urls=[],
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.WAITING_USER_APPROVAL.value,
                created_at=NOW,
            )
        )
        session.commit()
        interrupt_id = ReportRecoveryService(session).open_wait(
            task_id,
            plan_version=2,
            manifest_fingerprint="sha256:" + "c" * 64,
            failure_code="MODEL_OUTCOME_UNKNOWN",
        )
    request = ReportRecoveryRequest(
        interrupt_id=interrupt_id,
        idempotency_key="cas-recovery-01",
        expected_plan_version=2,
        expected_manifest_fingerprint="sha256:" + "c" * 64,
        action="approve_retry",
        approved_budget=ApprovedBudget(
            max_logical_calls=1,
            max_transport_attempts=1,
            max_wall_seconds=30,
        ),
        acknowledge_possible_duplicate_charge=True,
    )
    with Session(engine) as first:
        decision = ReportRecoveryService(first).decide(task_id, request)
    with Session(engine) as second:
        replay = ReportRecoveryService(second).decide(task_id, request)
        assert replay.request_id == decision.request_id
        stale = request.model_copy(update={"expected_plan_version": 9})
        with pytest.raises(ReportRecoveryError):
            ReportRecoveryService(second).decide(task_id, stale)


def test_outline_v2_does_not_force_the_sorted_repository():
    from mo_api.services.reader_report_outline import ReaderReportOutlineFinalizer
    from mo_api.services.report_chapter_support import server_outline_issues
    from mo_api.tests.helpers.report_support_cases import make_support_case
    from mo_api.tests.unit.test_reader_report_outline import _context, _outline

    case = make_support_case("proposal-only")
    assert "RESEARCH_OBJECT_MISMATCH" not in server_outline_issues(
        "比较两种方法的适用边界",
        case.contract,
    )
    finalizer = ReaderReportOutlineFinalizer()
    outline = _outline().model_copy(
        update={"central_question": "How does repo-b work and what trade-offs remain?"}
    )
    forced = finalizer.finalize(outline, _context())
    assert any("exact approved identifier" in item for item in forced.retry_feedback)
    finalizer.allow_multi_object = True
    opened = finalizer.finalize(outline, _context())
    assert all("exact approved identifier" not in item for item in opened.retry_feedback)


def test_needs_review_stage_is_not_cleared_to_running(engine):
    from mo_api.models.report_generation_stage import (
        ReportGenerationStageResult,
        ReportGenerationStageStatus,
    )
    from mo_api.storage.report_v3_repository import (
        ReportGenerationStageAmbiguous,
        ReportGenerationStageRepository,
    )
    from mo_api.storage.tables import ReportGenerationStageTable

    with Session(engine) as session:
        repo = ReportGenerationStageRepository(session)
        stage = ReportGenerationStageResult(
            id="stage-1",
            operation_key="op-1",
            task_id="t1",
            plan_version=1,
            artifact_source_fingerprint="sha256:" + "a" * 64,
            stage_name="outline_candidate",
            input_fingerprint="sha256:" + "b" * 64,
            prompt_version="prompt",
            logical_route="outline",
            model_profile_id="deterministic",
            status=ReportGenerationStageStatus.RUNNING,
            created_at=NOW,
            updated_at=NOW,
        )
        repo.claim(stage)
        repo.mark_needs_review(stage.id, error_summary="timeout", updated_at=NOW)
        session.commit()
        with pytest.raises(ReportGenerationStageAmbiguous):
            repo.claim(stage.model_copy(update={"id": "stage-2"}))
        kept = session.get(ReportGenerationStageTable, stage.id)
        assert kept is not None
        assert kept.status == "needs_review"


@pytest.mark.asyncio
async def test_shadow_counts_diff_without_extra_calls_or_v2_snapshot(engine, monkeypatch):
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "shadow",
    )
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
        stored = ReportSnapshotRepository(session).get_by_id(snapshot.id)
    assert stages.call_counts["outline"] == 1
    assert stored is not None
    assert stored.reader_contract_version is None
    manifest = stored.support_manifest or {}
    assert isinstance(manifest.get("support_diff_count"), int)
    assert "catalog" not in manifest
    assert "quote_or_summary" not in str(manifest)


@pytest.mark.asyncio
async def test_snapshot_stays_unconfirmed_until_operation_commits(engine):
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError

    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        pipeline.owns_final_commit = False

        def _boom(*args, **kwargs):
            raise RuntimeError("evaluation failed before commit")

        snapshot = await pipeline.generate("t1")
        snapshot_id = snapshot.id
        session.rollback()
        assert ReportSnapshotRepository(session).get_by_id(snapshot_id) is None
    with Session(engine) as session:
        _seed_approved_context(session, task_id="snapshot-commit")
        committed = await _pipeline(
            session,
            FakeStages(),
            operation_key="snapshot-commit:reader-ready:test",
            task_id="snapshot-commit",
        ).generate("snapshot-commit")
        session.commit()
        committed_id = committed.id
    with Session(engine) as other:
        assert ReportSnapshotRepository(other).get_by_id(committed_id) is not None
    with Session(engine) as session:
        _seed_approved_context(session, task_id="snapshot-failure")
        failed = _pipeline(
            session,
            FakeStages(),
            operation_key="snapshot-failure:reader-ready:test",
            task_id="snapshot-failure",
        )
        failed.owns_final_commit = False
        failed.quality_gate.evaluate = _boom
        with pytest.raises(ReaderReportPipelineError):
            await failed.generate("snapshot-failure")
    with Session(engine) as other:
        assert ReportSnapshotRepository(other).get_latest("snapshot-failure") is None


@pytest.mark.asyncio
async def test_expired_lease_can_resume_and_sqlite_checkpoint_survives(engine, monkeypatch, tmp_path):
    import sqlite3

    from langgraph.checkpoint.sqlite import SqliteSaver
    from mo_api.services.event_bus import EventBus
    from mo_api.storage.repositories import ExecutionLeaseRepository
    from mo_api.storage.tables import ExecutionLeaseTable

    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    task_id = "lease-task"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="resume after expiry",
                repo_urls=[],
                paper_urls=[],
                output_language="en",
                template="method_selection",
                permissions={},
                status=TaskStatus.EXECUTING.value,
                created_at=NOW,
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, "other-owner", ttl_seconds=60)
    calls: list[str] = []

    def _schedule(self, scheduled_task_id):
        calls.append(scheduled_task_id)
        return True

    monkeypatch.setattr(ExecutionService, "_schedule_run", _schedule)
    executor = ExecutionService(EventBus())
    assert await executor.reconcile_startup() == []
    for pending in list(executor._deferred_reconciliations.values()):
        pending.cancel()
    with Session(engine) as session:
        row = session.get(ExecutionLeaseTable, task_id)
        assert row is not None
        row.expires_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
        session.add(row)
        session.commit()
    assert await executor.reconcile_startup() == [task_id]
    path = tmp_path / "report-checkpoints.db"
    conn = sqlite3.connect(path, check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    config = {"configurable": {"thread_id": task_id, "checkpoint_ns": ""}}
    checkpoint = {
        "v": 1,
        "id": "cp-report-1",
        "ts": "2026-09-24T00:00:00.000000+00:00",
        "channel_values": {"goal": "resume after expiry"},
        "channel_versions": {"goal": "1"},
        "versions_seen": {},
        "pending_sends": [],
    }
    saver.put(
        config,
        checkpoint,
        {"source": "loop", "step": 0, "writes": None, "parents": {}},
        {},
    )
    conn.close()
    restored_conn = sqlite3.connect(path, check_same_thread=False)
    restored = SqliteSaver(restored_conn).get_tuple(config)
    restored_conn.close()
    assert restored is not None
    assert restored.checkpoint["channel_values"]["goal"] == "resume after expiry"


def test_honest_insufficient_length_is_not_blocking():
    from mo_api.models.report_v3 import ArtifactReference, ReportConclusionStatus, ReportSnapshot
    from mo_api.services.research_quality import ReportQualityGate
    from mo_api.tests.unit.test_research_quality_gate import _artifacts, _context

    artifacts = _artifacts()
    snapshot = ReportSnapshot.model_construct(
        task_id="t1",
        conclusion_status=ReportConclusionStatus.INSUFFICIENT,
        artifact_references=[
            ArtifactReference(
                artifact_type=kind,
                artifact_id=artifact.id,
                version=artifact.version,
            )
            for kind, artifact in artifacts.items()
        ],
        sections=[],
    )
    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1",
        snapshot_id="s1",
        artifacts=artifacts,
        evidence_items=_context().evidence_items,
        snapshot=snapshot,
        output_language="zh",
    )
    hint = next(issue for issue in result.non_blocking_issues if issue.code == "READING_LENGTH_HINT")
    assert hint.blocking is False
    assert "READING_LENGTH_HINT" not in {issue.code for issue in result.blocking_issues}


@pytest.mark.asyncio
async def test_four_templates_reach_snapshot_confirm_or_history(engine, monkeypatch):
    from mo_api.tests.helpers.report_support_cases import support_template_names
    from mo_api.tests.unit.test_reader_report_pipeline import _pipeline, _seed_approved_context

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "legacy",
    )
    for template in support_template_names():
        task_id = f"tpl-{template}"
        stages = FakeStages()
        with Session(engine) as session:
            _seed_approved_context(session, task_id=task_id, template=template)
            snapshot = await _pipeline(
                session,
                stages,
                operation_key=f"{task_id}:reader-ready:test",
                task_id=task_id,
            ).generate(task_id)
            stored = ReportSnapshotRepository(session).get_by_id(snapshot.id)
            assert stored is not None
            assert len(stored.sections) == len(CANONICAL_SECTION_KEYS)
            index = ReportEvidenceIndexService(session).get(task_id, stored.version)
            assert index.unresolved_references == [] or index.items is not None
            before = stored.version
            try:
                ReportService(session).confirm_report(task_id, snapshot_version=stored.version)
            except Exception:
                latest = ReportSnapshotRepository(session).get_latest(task_id)
                assert latest is not None
                assert latest.version == before
        assert stages.call_counts["outline"] >= 1


def test_old_coverage_gap_rows_still_load():
    from mo_api.models.research_artifact import CoverageGap

    gap = CoverageGap.model_validate({"topic": "cost", "reason": "not reported"})
    assert gap.code is None
    assert gap.object_refs == []
    assert gap.criterion_id is None


def test_run_log_clears_the_specific_gap_code():
    from mo_api.models.enums import SourceType
    from mo_api.models.research_artifact import ArtifactType
    from mo_api.tests.unit.test_artifact_builders import _method_case

    url = "https://github.com/owner/repo-a"
    _, missing = _method_case(
        [{"name": "repo-a", "url": url, "evidence": [("ev-doc", url, SourceType.REPO_FILE)]}],
        [],
    )
    assert any(
        gap.code == "RUN_LOG_MISSING"
        for gap in missing[ArtifactType.EVIDENCE_MAP].payload.coverage_gaps
    )
    assert missing[ArtifactType.EVIDENCE_MAP].claims
    _, present = _method_case(
        [{"name": "repo-a", "url": url, "evidence": [("ev-run", url, SourceType.RUN_LOG)]}],
        [],
    )
    assert present[ArtifactType.EVIDENCE_MAP].claims
    assert not any(
        gap.code == "RUN_LOG_MISSING"
        for gap in present[ArtifactType.EVIDENCE_MAP].payload.coverage_gaps
    )


def test_no_recorded_conflict_is_not_a_proved_absence():
    from mo_api.models.research_artifact import ArtifactType
    from mo_api.tests.helpers.report_support_cases import make_support_case

    case = make_support_case("evidence-map-only")
    assert case.artifacts[ArtifactType.EVIDENCE_MAP].payload.contradictions == []
    banned = ("no conflict", "proved no conflict", "无冲突", "已证明没有冲突")
    for entry in case.catalog.entries:
        if entry.kind == "gap" or (entry.label is not None and entry.label.value == "pending"):
            continue
        lowered = entry.text.casefold()
        assert not any(phrase in lowered or phrase in entry.text for phrase in banned)


def test_proposal_is_not_a_completed_result():
    draft, packet, catalog = _binding_case("实验已经验证方案优于基线。", "proposal")
    issues = validate_bindings(draft, packet, catalog)
    assert "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED" in {item.code for item in issues}


def test_proposal_gap_and_scope_anchors_fit_generation_and_the_final_gate():
    from mo_api.models.reader_report import (
        NarrativeParagraph,
        NarrativeSectionGeneration,
        NarrativeSentenceField,
        NarrativeSentenceLocation,
    )
    from mo_api.models.report_support import SentenceBindingV2
    from mo_api.models.research_artifact import coverage_gap_reason
    from mo_api.services.reader_report_prompts import generation_anchor_from_row
    from mo_api.services.report_chapter_support import build_section_packet
    from mo_api.services.report_support_policy import project_anchor_catalog
    from mo_api.tests.helpers.report_support_cases import make_support_case

    case = make_support_case("evidence-map-only")
    preflight = case.preflight()
    kinds = set()
    for section_key in (
        "conclusion",
        "problem_framing",
        "gaps_and_contradictions",
        "experiment_plan",
    ):
        chapter = case.chapter(preflight, section_key)
        packet = build_section_packet(
            case.contract, case.catalog, chapter, case.context.evidence_items
        )
        for row in project_anchor_catalog(packet):
            anchor = generation_anchor_from_row(row)
            kinds.add((row["relationship"], anchor.label.value))
            NarrativeSectionGeneration(
                section_key=section_key,
                title="Bounded section",
                lead=(str(row["topic"])[:120] or "Bounded section lead."),
                paragraphs=[
                    NarrativeParagraph(anchor="p1", text="The section stays inside the anchor.")
                ],
                sentence_bindings=[
                    {
                        "location": {
                            "field": "lead",
                            "paragraph_anchor": None,
                            "item_index": None,
                            "sentence_index": 0,
                        },
                        "kind": "limitation" if anchor.relationship.value == "gap" else "proposal",
                        "anchors": [anchor.model_dump(mode="json")],
                    }
                ],
            )
    assert ("gap", "pending") in kinds
    assert ("support", "pending") in kinds
    gap_text = coverage_gap_reason(
        missing="no run log was recorded",
        affects="measured performance stays unsettled",
        next_step="collect a run log before stating a measured result",
    )
    honest, packet, catalog = _binding_case(gap_text, "structural")
    gap_entry = packet.selected_support_entries[0].model_copy(
        update={
            "kind": "gap",
            "allowed_uses": ("gap_notice",),
            "text": gap_text,
            "label": None,
            "evidence_refs": (),
        }
    )
    packet = packet.model_copy(update={"selected_support_entries": (gap_entry,)})
    catalog = catalog.model_copy(update={"entries": (gap_entry,)})
    honest = honest.model_copy(
        update={
            "lead": gap_text,
            "bindings": (
                SentenceBindingV2(
                    location=NarrativeSentenceLocation(field=NarrativeSentenceField.LEAD),
                    sentence_hash="sha256:" + "f" * 64,
                    kind="gap",
                    support_ids=(gap_entry.support_id,),
                ),
            ),
        }
    )
    assert validate_bindings(honest, packet, catalog) == []
    bare = honest.model_copy(
        update={
            "lead": "The template sentence is a fact.",
            "bindings": (
                SentenceBindingV2(
                    location=NarrativeSentenceLocation(field=NarrativeSentenceField.LEAD),
                    sentence_hash="sha256:" + "f" * 64,
                    kind="assertion",
                    support_ids=(),
                ),
            ),
        }
    )
    assert validate_bindings(bare, packet, catalog)

    from mo_api.models.enums import ClaimLabel
    from mo_api.models.reader_report import (
        NarrativeClaimAnchor,
        NarrativeSectionDraft,
        NarrativeSentence,
        NarrativeSentenceKind,
        SectionEvidencePacket,
    )
    from mo_api.services.reader_report_validation import (
        ReaderReportValidator,
        bind_narrative_draft_fingerprints,
    )
    from mo_api.services.report_final_gate import current_publish_blockers

    conclusion = case.chapter(preflight, "conclusion")
    cited = build_section_packet(
        case.contract, case.catalog, conclusion, case.context.evidence_items
    )
    by_kind = {}
    for entry in cited.selected_support_entries:
        by_kind.setdefault(entry.kind, entry)
    assert {"proposal", "gap", "constraint"} <= set(by_kind)
    rows = {row["claim_id"]: row for row in project_anchor_catalog(cited)}
    proposal = by_kind["proposal"]
    gap_support = by_kind["gap"]
    scope_entry = by_kind["constraint"]
    lead = "Evaluate the candidate only under the stated condition"
    paragraph = "The approved scope stays the frozen boundary"
    limitation = "No run log was recorded so measured performance stays unsettled"
    bare = NarrativeSectionDraft(
        section_key="conclusion",
        title="Bounded section",
        lead=lead,
        paragraphs=[NarrativeParagraph(anchor="p1", text=paragraph)],
        limitations=[limitation],
    )
    from mo_api.services.reader_report_validation import iter_narrative_sentences

    kind_by_field = {
        NarrativeSentenceField.TITLE: NarrativeSentenceKind.TEACHING,
        NarrativeSentenceField.LEAD: NarrativeSentenceKind.PROPOSAL,
        NarrativeSentenceField.PARAGRAPH: NarrativeSentenceKind.TEACHING,
        NarrativeSentenceField.LIMITATION: NarrativeSentenceKind.LIMITATION,
    }
    sentences = iter_narrative_sentences(bare)
    row_by_field = {
        NarrativeSentenceField.LEAD: rows[proposal.support_id],
        NarrativeSentenceField.PARAGRAPH: rows[scope_entry.support_id],
        NarrativeSentenceField.LIMITATION: rows[gap_support.support_id],
    }

    def _cite(row, location):
        return NarrativeClaimAnchor(
            location=location,
            paragraph_anchor=location.paragraph_anchor,
            sentence_index=location.sentence_index,
            claim_id=str(row["claim_id"]),
            evidence_ids=list(row["evidence_ids"]),
            label=row["label"],
            relationship=row["relationship"],
            requires_user_review=bool(row["requires_user_review"]),
        )

    draft = bind_narrative_draft_fingerprints(
        bare.model_copy(
            update={
                "sentence_annotations": [
                    NarrativeSentence(
                        location=location,
                        text=text,
                        kind=kind_by_field[location.field],
                    )
                    for location, text in sentences
                ],
                "claim_anchors": [
                    _cite(row_by_field[location.field], location)
                    for location, _text in sentences
                    if location.field in row_by_field
                ],
            }
        )
    )
    v1_packet = SectionEvidencePacket(
        task_id=case.contract.task_id,
        section_key="conclusion",
        research_question=case.contract.goal,
        scope=list(case.contract.approved_objects),
        fingerprint="sha256:" + "a" * 64,
    )
    validator = ReaderReportValidator()
    issues, _invalid = validator._validate_claim_anchors(
        stage_name="edited_drafts",
        drafts=[draft],
        packets={"conclusion": v1_packet},
        claims={},
        evidence_by_id={item.id: item for item in case.context.evidence_items},
        task_id=case.contract.task_id,
        artifact_task_ids={case.contract.task_id},
        support_entries=cited.selected_support_entries,
    )
    assert current_publish_blockers(issues) == []
    measured = draft.model_copy(deep=True)
    measured.limitations = ["The method has been verified."]
    measured.sentence_annotations[3].text = "The method has been verified."
    measured = bind_narrative_draft_fingerprints(measured)
    measured_issues, _invalid = validator._validate_claim_anchors(
        stage_name="edited_drafts",
        drafts=[measured],
        packets={"conclusion": v1_packet},
        claims={},
        evidence_by_id={item.id: item for item in case.context.evidence_items},
        task_id=case.contract.task_id,
        artifact_task_ids={case.contract.task_id},
        support_entries=cited.selected_support_entries,
    )
    assert current_publish_blockers(measured_issues)
    assert any(item.code == "NARRATIVE_CLAIM_ANCHOR_INVALID" for item in measured_issues)
    fake_fact = draft.model_copy(deep=True)
    fake_fact.claim_anchors[0].claim_id = "missing-claim"
    fake_fact.claim_anchors[0].label = ClaimLabel.FACT
    fake_fact = bind_narrative_draft_fingerprints(fake_fact)
    fact_issues, _invalid = validator._validate_claim_anchors(
        stage_name="edited_drafts",
        drafts=[fake_fact],
        packets={"conclusion": v1_packet},
        claims={},
        evidence_by_id={item.id: item for item in case.context.evidence_items},
        task_id=case.contract.task_id,
        artifact_task_ids={case.contract.task_id},
        support_entries=cited.selected_support_entries,
    )
    assert any(item.code == "NARRATIVE_CLAIM_ANCHOR_INVALID" for item in fact_issues)
    assert current_publish_blockers(fact_issues)
    del NarrativeParagraph


def test_stuck_evidence_id_failure_opens_recovery_without_starting_sanitized_unknown_crash(engine):
    from datetime import timedelta

    from mo_api.storage.tables import ExecutionBoundaryTable, ResearchGenerationOperationTable

    task_id = "sanitized-stuck"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="compare",
                repo_urls=[],
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.EXECUTING.value,
                created_at=NOW,
            )
        )
        session.add(
            ResearchGenerationOperationTable(
                operation_key=f"{task_id}:report",
                task_id=task_id,
                owner="reader-pipeline",
                target_kind="report",
                target_key="full",
                input_fingerprint="sha256:stuck",
                status="needs_review",
                started_at=NOW - timedelta(minutes=5),
                completed_at=NOW,
                error_summary="Generation failed; details were sanitized",
            )
        )
        session.commit()
        interrupt_id = ReportRecoveryService(session).open_stuck_evidence_recovery(task_id)
        pending = PendingInterruptRepository(session).get_active(task_id)
        boundary = session.get(ExecutionBoundaryTable, interrupt_id)
        task = TaskRepository(session).get(task_id)
    assert interrupt_id
    assert pending is not None and pending.kind is InterruptKind.REPORT_RECOVERY
    assert pending.status is InterruptStatus.WAITING_USER
    assert boundary is not None and boundary.failure_code == "MODEL_RETRYABLE_FAILURE"
    assert boundary.failure_data["request_state"] == "not_sent"
    assert task is not None and task.status is TaskStatus.WAITING_USER_APPROVAL
    with Session(engine) as session:
        again = ReportRecoveryService(session).open_stuck_evidence_recovery(task_id)
    assert again is None
