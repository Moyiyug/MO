"""Explicitly approved, bounded acceptance coverage for the live DeepSeek lane.

This module is deliberately skipped unless ``MO_RUN_LIVE_MODEL_TESTS=1``.  It
uses the production reader-report stages and gateway; default collection and
the normal suite never instantiate a provider client or make a network call.
"""

from __future__ import annotations

import asyncio
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlmodel import Session, select

from mo_api.adapters.model_gateway.gateway import ModelGateway, get_model_gateway
from mo_api.adapters.model_gateway.recipes import get_recipe
from mo_api.models.enums import EvidenceStrength, OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.plan import Plan
from mo_api.models.repo import RepoCard
from mo_api.models.reader_report import (
    GlobalEditResult,
    NarrativeSectionDraft,
    ReaderReportOutline,
    SectionEvidencePacket,
)
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS, RegenerateSectionRequest
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.artifact_builders import ArtifactBuildRequest, ArtifactBuilderRegistry
from mo_api.services.reader_report_pipeline import (
    DefaultReaderReportStages,
    ReaderReadyReportPipeline,
)
from mo_api.services.reader_report_llm import ReaderReportStageError
from mo_api.services.reader_report_outline import ReaderReportOutlineFinalizer
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_v3_regeneration import ResearchReportRegenerationService
from mo_api.storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from mo_api.storage.research_artifact_repository import ResearchArtifactRepository
from mo_api.storage.tables import (
    EvidenceTable,
    PlanTable,
    RepoCardTable,
    ReportGenerationStageTable,
    TaskTable,
)
from mo_api.tests.live_acceptance_artifacts import write_live_acceptance_artifacts
from mo_api.tests.live_acceptance_artifacts import classify_live_failure
from mo_api.services.reader_report_validation import narrative_report_fingerprint


pytestmark = [
    pytest.mark.live_model,
    pytest.mark.skipif(
        os.getenv("MO_RUN_LIVE_MODEL_TESTS") != "1",
        reason="set MO_RUN_LIVE_MODEL_TESTS=1 for approved live DeepSeek tests",
    ),
]


_LIVE_ARTIFACT_DIR = (
    Path(__file__).resolve().parents[5] / ".superpowers" / "sdd" / "live-deepseek"
)
_EXPECTED_ROUTES = {
    "report.outline",
    "report.section",
    "report.grounding",
    "report.pedagogy",
    "report.editor",
}
_TARGET_SECTION = "problem_framing"
_TARGET_FEEDBACK = (
    "请在不新增事实、不改变证据边界的前提下，为本节增加适合本科生理解的分步解释，"
    "并澄清一个常见误解。"
)
_LOGICAL_CALL_BUDGET = 80


class _LiveLogicalCallBudgetExceeded(RuntimeError):
    """Fail closed before issuing a provider call beyond the approved budget."""


class _CountingModelGateway:
    """Transparent gateway decorator that retains only route/profile counts."""

    def __init__(self, delegate: ModelGateway, *, budget: int = _LOGICAL_CALL_BUDGET) -> None:
        self._delegate = delegate
        self.store = delegate.store
        self.budget = budget
        self.current_route: str | None = None
        self.phase = "setup"
        self.calls: Counter[tuple[str, str]] = Counter()
        self.phase_calls: Counter[str] = Counter()
        self.phase_routes: Counter[tuple[str, str]] = Counter()

    @property
    def total_calls(self) -> int:
        return sum(self.calls.values())

    def begin_phase(self, phase: str) -> None:
        self.phase = phase
        self.phase_calls.setdefault(phase, 0)

    def resolve_role(self, role):
        return self._delegate.resolve_role(role)

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        if self.total_calls >= self.budget:
            raise _LiveLogicalCallBudgetExceeded("logical call budget exhausted")
        profile = self.resolve_role(get_recipe(recipe_id).role)
        route = self.current_route or recipe_id
        self.calls[(route, profile.id)] += 1
        self.phase_calls[self.phase] += 1
        self.phase_routes[(self.phase, route)] += 1
        return await self._delegate.complete_recipe(recipe_id, messages, **kwargs)

    async def complete(self, profile, messages, **kwargs):
        if self.total_calls >= self.budget:
            raise _LiveLogicalCallBudgetExceeded("logical call budget exhausted")
        route = self.current_route or "unattributed"
        self.calls[(route, profile.id)] += 1
        self.phase_calls[self.phase] += 1
        self.phase_routes[(self.phase, route)] += 1
        # Forward without retaining prompts, headers, keys, or provider text.
        # The decorator intentionally never stores prompts, headers, keys, or text.
        return await self._delegate.complete(profile, messages, **kwargs)


class _CountingReaderReportStages:
    """Preserve DefaultReaderReportStages behavior while labelling gateway calls."""

    def __init__(self, delegate: DefaultReaderReportStages, gateway: _CountingModelGateway) -> None:
        self._delegate = delegate
        self._gateway = gateway
        self.last_stage = "setup"
        self.failure_code: str | None = None
        self.schema_validation_errors: tuple[dict[str, object], ...] = ()
        self.outline_candidates: dict[int, ReaderReportOutline] = {}

    def identity(self, stage_name: str):
        return self._delegate.identity(stage_name)

    async def _call(self, stage_name: str, method, *args, **kwargs):
        self.last_stage = stage_name
        self._gateway.current_route = self.identity(stage_name).logical_route
        try:
            return await method(*args, **kwargs)
        except Exception as exc:
            self.failure_code = classify_live_failure(exc)
            if isinstance(exc, ReaderReportStageError):
                self.schema_validation_errors = exc.schema_validation_errors
            raise
        finally:
            self._gateway.current_route = None

    async def plan_outline(self, *args, **kwargs):
        candidate = await self._call(
            "outline_candidate", self._delegate.plan_outline, *args, **kwargs
        )
        attempt = kwargs.get("attempt", len(self.outline_candidates) + 1)
        if isinstance(candidate, ReaderReportOutline) and isinstance(attempt, int):
            self.outline_candidates[attempt] = candidate
        return candidate

    async def repair_outline(self, *args, **kwargs):
        candidate = await self._call(
            "outline_repair", self._delegate.repair_outline, *args, **kwargs
        )
        if isinstance(candidate, ReaderReportOutline):
            attempt = max(self.outline_candidates, default=0) + 1
            self.outline_candidates[attempt] = candidate
        return candidate

    async def write_section(self, *args, **kwargs):
        return await self._call("section_write", self._delegate.write_section, *args, **kwargs)

    async def review_grounding(self, *args, **kwargs):
        return await self._call("grounding_review", self._delegate.review_grounding, *args, **kwargs)

    async def review_pedagogy(self, *args, **kwargs):
        return await self._call("pedagogy_review", self._delegate.review_pedagogy, *args, **kwargs)

    async def edit(self, *args, **kwargs):
        return await self._call("constrained_editor", self._delegate.edit, *args, **kwargs)


def _seed_chinese_reader_context(session: Session, task_id: str) -> set[str]:
    now = datetime.now(timezone.utc)
    repo_urls = [
        "https://github.com/example/retrieval-a",
        "https://github.com/example/retrieval-b",
    ]
    session.add(
        TaskTable(
            id=task_id,
            goal="比较两种检索增强生成流程，并形成面向本科生的证据受限方法报告。",
            repo_urls=repo_urls,
            paper_urls=["https://example.org/retrieval-study"],
            output_language=OutputLanguage.ZH.value,
            template="method_selection",
            permissions={"allow_repo_clone": False},
            status=TaskStatus.EXECUTING.value,
            created_at=now,
        )
    )
    plan = Plan(
        id=f"{task_id}-plan-v1",
        task_id=task_id,
        task_summary="在已批准范围内比较两个检索流程，保留不确定性和证据边界。",
        confirmed_context=repo_urls,
        unknowns=["真实部署成本仍需在受控实验中验证。"],
        risk_summary=["本验收只生成文本，不执行仓库或外部工具。"],
    )
    session.add(
        PlanTable(
            id=plan.id,
            task_id=task_id,
            version=1,
            thread_id=f"{task_id}:v1",
            plan_data=plan.model_dump(mode="json"),
            approved=True,
            created_at=now,
        )
    )
    for index, repo_url in enumerate(repo_urls, start=1):
        card = RepoCard(
            id=f"{task_id}-repo-{index}",
            task_id=task_id,
            repo_url=repo_url,
            repo_name=f"retrieval-{index}",
            summary=f"检索流程 {index} 的公开实现与使用说明。",
            project_type="library",
            evidence_ids=[f"{task_id}-e{index}"],
        )
        session.add(
            RepoCardTable(
                id=card.id,
                task_id=task_id,
                repo_url=repo_url,
                card_data=card.model_dump(mode="json"),
            )
        )

    evidence_rows = [
        (SourceType.REPO_FILE, repo_urls[0], "README", "流程 A 公开了索引、检索与生成三个可复查步骤。"),
        (SourceType.REPO_FILE, repo_urls[1], "README", "流程 B 公开了分块策略、检索接口与评估入口。"),
        (SourceType.PAPER, "https://example.org/retrieval-study", "section-2", "对照研究指出检索设置会影响回答的可追溯性。"),
        (SourceType.WEB, "https://example.org/evaluation-guide", "guide", "评估指南要求把结论与可定位来源对应。"),
        (SourceType.RUN_LOG, "local:acceptance-fixture", "run-1", "固定夹具校验了八个章节所需的证据对象均可解析。"),
        (SourceType.PAPER, "https://example.org/retrieval-study", "section-4", "该研究将数据覆盖不足列为需要明确披露的不确定性。"),
        (SourceType.REPO_FILE, repo_urls[0], "docs/evaluation", "流程 A 的文档列出可比较的评估指标与失败条件。"),
        (SourceType.REPO_FILE, repo_urls[1], "docs/evaluation", "流程 B 的文档列出复现实验的输入、输出与限制。"),
    ]
    known_ids: set[str] = set()
    for index, (source_type, source_uri, locator, summary) in enumerate(evidence_rows, start=1):
        evidence_id = f"{task_id}-e{index}"
        known_ids.add(evidence_id)
        item = EvidenceItem(
            id=evidence_id,
            task_id=task_id,
            source_type=source_type,
            source_uri=source_uri,
            locator=locator,
            quote_or_summary=summary,
            strength=EvidenceStrength.STRONG,
            created_at=now,
        )
        session.add(
            EvidenceTable(
                id=item.id,
                task_id=task_id,
                source_uri=item.source_uri,
                locator=item.locator,
                evidence_data=item.model_dump(mode="json"),
            )
        )
    session.commit()
    return known_ids


def _stage_route_counts(session: Session, task_id: str) -> Counter[str]:
    rows = session.exec(
        select(ReportGenerationStageTable).where(
            ReportGenerationStageTable.task_id == task_id
        )
    ).all()
    return Counter(row.logical_route for row in rows)


def _report_stage_rows(
    session: Session, task_id: str
) -> list[ReportGenerationStageTable]:
    return list(
        session.exec(
            select(ReportGenerationStageTable).where(
                ReportGenerationStageTable.task_id == task_id
            )
        ).all()
    )


def _primary_section_write_count(session: Session, task_id: str) -> int:
    return len(
        session.exec(
            select(ReportGenerationStageTable).where(
                ReportGenerationStageTable.task_id == task_id
            ).where(ReportGenerationStageTable.stage_name == "section_write")
        ).all()
    )


def _stage_name_counts(session: Session, task_id: str) -> Counter[str]:
    return Counter(
        row.stage_name
        for row in session.exec(
            select(ReportGenerationStageTable).where(
                ReportGenerationStageTable.task_id == task_id
            )
        ).all()
    )


def _counter_delta(after: Counter[str], before: Counter[str]) -> dict[str, int]:
    return {
        key: count - before.get(key, 0)
        for key, count in after.items()
        if count > before.get(key, 0)
    }


def _section_stage_rows(
    session: Session,
    task_id: str,
    section_key: str,
    *,
    primary_only: bool = False,
) -> list[ReportGenerationStageTable]:
    statement = select(ReportGenerationStageTable).where(
        ReportGenerationStageTable.task_id == task_id
    ).where(ReportGenerationStageTable.section_key == section_key)
    if primary_only:
        statement = statement.where(ReportGenerationStageTable.stage_name == "section_write")
    else:
        statement = statement.where(
            ReportGenerationStageTable.stage_name.in_(
                [
                    "section_write",
                    "section_grounding_regeneration",
                    "section_pedagogy_regeneration",
                ]
            )
        )
    return list(
        session.exec(
            statement.order_by(
                ReportGenerationStageTable.created_at,
                ReportGenerationStageTable.id,
            )
        ).all()
    )


def _latest_packet(
    session: Session,
    task_id: str,
    section_key: str,
) -> SectionEvidencePacket:
    rows = list(
        session.exec(
            select(ReportGenerationStageTable)
            .where(ReportGenerationStageTable.task_id == task_id)
            .where(ReportGenerationStageTable.section_key == section_key)
            .where(ReportGenerationStageTable.stage_name == "evidence_packet")
            .order_by(
                ReportGenerationStageTable.created_at,
                ReportGenerationStageTable.id,
            )
        ).all()
    )
    assert rows and rows[-1].structured_output is not None
    return SectionEvidencePacket.model_validate(rows[-1].structured_output)


def _contains_cjk_prose(value: str) -> bool:
    return any("\u4e00" <= character <= "\u9fff" for character in value)


def _targeted_editor_output(
    session: Session,
    task_id: str,
    existing_editor_ids: set[str],
) -> GlobalEditResult:
    rows = [
        row
        for row in session.exec(
            select(ReportGenerationStageTable)
            .where(ReportGenerationStageTable.task_id == task_id)
            .where(ReportGenerationStageTable.stage_name == "constrained_editor")
            .order_by(ReportGenerationStageTable.created_at, ReportGenerationStageTable.id)
        ).all()
        if row.id not in existing_editor_ids
    ]
    assert len(rows) == 1
    assert rows[0].operation_key.startswith(f"{task_id}:regen:")
    assert rows[0].structured_output is not None
    return GlobalEditResult.model_validate(rows[0].structured_output)


def _write_failure_artifacts(
    gateway: _CountingModelGateway | None,
    stages: _CountingReaderReportStages | None,
    exc: Exception,
    *,
    context=None,
    artifacts=None,
) -> None:
    retry_limit = gateway._delegate.max_retries if gateway is not None else 0
    failure_code = (
        stages.failure_code
        if stages is not None and stages.failure_code is not None
        else classify_live_failure(exc)
    )
    failure_stage = (
        "deterministic_validation"
        if failure_code == "DETERMINISTIC_QUALITY_GATE"
        else stages.last_stage if stages is not None else "setup"
    )
    snapshot_summary: dict[str, object] = {
        "error": {
            "code": failure_code,
            "stage": failure_stage,
        }
    }
    if stages is not None and context is not None and artifacts is not None:
        snapshot_summary["outline_finalization_attempts"] = [
            {
                "attempt": attempt,
                "blocking_issue_codes": ReaderReportOutlineFinalizer()
                .finalize(candidate, context, artifacts=artifacts)
                .blocking_issue_codes,
            }
            for attempt, candidate in sorted(stages.outline_candidates.items())
        ]
    if (
        stages is not None
        and failure_code == "SCHEMA_VALIDATION"
        and stages.schema_validation_errors
    ):
        snapshot_summary["schema_validation_errors"] = list(
            stages.schema_validation_errors
        )
    write_live_acceptance_artifacts(
        _LIVE_ARTIFACT_DIR,
        call_summary={
            "route_profile_call_counts": [
                {"route": route, "profile_id": profile_id, "call_count": count}
                for (route, profile_id), count in sorted(
                    gateway.calls.items() if gateway is not None else []
                )
            ],
            "total_calls": gateway.total_calls if gateway is not None else 0,
            "http_max_retries": retry_limit,
            "counts_are_logical_calls": True,
            "logical_call_budget": _LOGICAL_CALL_BUDGET,
            "phase_call_deltas": dict(gateway.phase_calls) if gateway else {},
            "phase_route_deltas": {
                phase: {
                    route: count
                    for (recorded_phase, route), count in gateway.phase_routes.items()
                    if recorded_phase == phase
                }
                for phase in (gateway.phase_calls if gateway else [])
            },
        },
        snapshot_summary=snapshot_summary,
        report_before="",
        report_after="",
        acceptance_note=(
            "Live acceptance stopped after a bounded logical failure; provider HTTP "
            f"retries were bounded at {retry_limit} and every logical model call "
            "was counted."
        ),
    )


@pytest.mark.asyncio
async def test_live_deepseek_chinese_reader_report_and_targeted_regeneration(engine):
    """Run one approved full report and one bounded section revision through production code."""

    task_id = "live-deepseek-reader-report"
    gateway: _CountingModelGateway | None = None
    stages: _CountingReaderReportStages | None = None
    before_snapshot = None
    after_snapshot = None
    context = None
    artifacts = None
    try:
        gateway = _CountingModelGateway(get_model_gateway())
        assert asyncio.iscoroutinefunction(gateway._delegate._complete_provider_call)
        assert gateway._delegate.timeout_seconds > 0
        configured_profile_ids = {
            recipe_id: gateway.resolve_role(get_recipe(recipe_id).role).id
            for recipe_id in _EXPECTED_ROUTES
        }
        configured_profiles = {
            route: gateway.store.by_id(profile_id)
            for route, profile_id in configured_profile_ids.items()
        }
        assert all(profile is not None for profile in configured_profiles.values())
        assert all(
            profile.provider == "deepseek"
            and profile.capabilities.text
            and profile.capabilities.json_mode
            for profile in configured_profiles.values()
            if profile is not None
        )
        stages = _CountingReaderReportStages(DefaultReaderReportStages(gateway), gateway)
        with Session(engine) as session:
            known_evidence_ids = _seed_chinese_reader_context(session, task_id)
            context = ReportContextService(session).build(task_id)
            candidates = ArtifactBuilderRegistry.deterministic().build_all(
                ArtifactBuildRequest(context=context, generation_reason="live_acceptance")
            )
            artifact_repo = ResearchArtifactRepository(session)
            artifacts = {
                artifact_type: artifact_repo.create_next(candidates[artifact_type])
                for artifact_type in ArtifactType
            }
            session.commit()
            assert set(artifacts) == set(ArtifactType)
            assert all(artifact.evidence_ids for artifact in artifacts.values())

            gateway.begin_phase("full")
            before_full_stages = _stage_name_counts(session, task_id)
            before_snapshot = await ReaderReadyReportPipeline(
                session,
                context=context,
                artifacts=artifacts,
                operation_key=f"{task_id}:live:full",
                stages=stages,
            ).generate(task_id)
            before_primary_writes = _primary_section_write_count(session, task_id)
            full_stage_delta = _counter_delta(
                _stage_name_counts(session, task_id), before_full_stages
            )

            def reader_pipeline_factory(regeneration_session, **kwargs):
                return ReaderReadyReportPipeline(
                    regeneration_session,
                    stages=stages,
                    **kwargs,
                )

            request = RegenerateSectionRequest(
                base_version=before_snapshot.version,
                feedback=_TARGET_FEEDBACK,
                feedback_category="depth",
                idempotency_key="live-deepseek-depth-0001",
            )
            gateway.begin_phase("targeted")
            before_targeted_stages = _stage_name_counts(session, task_id)
            existing_editor_ids = {
                row.id
                for row in session.exec(
                    select(ReportGenerationStageTable)
                    .where(ReportGenerationStageTable.task_id == task_id)
                    .where(ReportGenerationStageTable.stage_name == "constrained_editor")
                ).all()
            }
            regeneration = await ResearchReportRegenerationService(
                session,
                reader_pipeline_factory=reader_pipeline_factory,
            ).regenerate_section(task_id, _TARGET_SECTION, request)
            after_snapshot = ReportSnapshotRepository(session).get_by_id(
                regeneration.snapshot.id
            )
            assert after_snapshot is not None
            targeted_stage_delta = _counter_delta(
                _stage_name_counts(session, task_id), before_targeted_stages
            )
            primary_rows = _section_stage_rows(
                session, task_id, _TARGET_SECTION, primary_only=True
            )
            assert len(primary_rows) == 2
            assert all(row.structured_output is not None for row in primary_rows)
            initial_draft = NarrativeSectionDraft.model_validate(primary_rows[0].structured_output)
            targeted_draft = NarrativeSectionDraft.model_validate(primary_rows[1].structured_output)
            assert narrative_report_fingerprint([initial_draft]) != narrative_report_fingerprint([targeted_draft])
            assert initial_draft.model_dump(mode="json") != targeted_draft.model_dump(mode="json")
            assert targeted_draft.misconception_corrections
            assert targeted_draft.teaching_examples or len(targeted_draft.paragraphs) > len(initial_draft.paragraphs)
            targeted_editor = _targeted_editor_output(
                session, task_id, existing_editor_ids
            )
            targeted_editor_draft = next(
                draft
                for draft in targeted_editor.edited_section_drafts
                if draft.section_key == _TARGET_SECTION
            )
            assert targeted_editor_draft.misconception_corrections

            before_reuse_calls = gateway.total_calls
            before_reuse_versions = [
                item.version for item in ReportSnapshotRepository(session).list_versions(task_id)
            ]
            before_reuse_latest = ReportSnapshotRepository(session).get_latest(task_id)
            assert before_reuse_latest is not None and before_reuse_latest.version == 2
            gateway.begin_phase("idempotent_reuse")
            before_reuse_stages = _stage_name_counts(session, task_id)
            repeated = await ResearchReportRegenerationService(
                session,
                reader_pipeline_factory=reader_pipeline_factory,
            ).regenerate_section(task_id, _TARGET_SECTION, request)
            assert repeated.snapshot.id == after_snapshot.id
            assert gateway.total_calls == before_reuse_calls
            assert [
                item.version for item in ReportSnapshotRepository(session).list_versions(task_id)
            ] == before_reuse_versions
            latest_after_reuse = ReportSnapshotRepository(session).get_latest(task_id)
            assert latest_after_reuse is not None and latest_after_reuse.version == 2
            assert ReportSnapshotRepository(session).get_version(task_id, 1) is not None
            assert ReportSnapshotRepository(session).get_version(task_id, 2) is not None
            reuse_stage_delta = _counter_delta(
                _stage_name_counts(session, task_id), before_reuse_stages
            )
            assert not reuse_stage_delta
            assert _primary_section_write_count(session, task_id) == before_primary_writes + 1

            evaluations = [
                ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
                for snapshot in (before_snapshot, after_snapshot)
            ]
            assert all(evaluation is not None for evaluation in evaluations)
            assert all(evaluation.evaluator_version == "deterministic-v1" for evaluation in evaluations)
            assert all(evaluation.deterministic_gate_passed for evaluation in evaluations)

            assert before_snapshot.version == 1
            assert after_snapshot.version == 2
            assert after_snapshot.supersedes_id == before_snapshot.id
            assert [section.key for section in before_snapshot.sections] == list(CANONICAL_SECTION_KEYS)
            assert [section.key for section in after_snapshot.sections] == list(CANONICAL_SECTION_KEYS)
            assert after_snapshot.output_language is OutputLanguage.ZH
            assert all(
                _contains_cjk_prose(section.markdown)
                for section in before_snapshot.sections
            )
            assert all(
                _contains_cjk_prose(section.markdown)
                for section in after_snapshot.sections
            )
            before_final_target = next(
                section
                for section in before_snapshot.sections
                if section.key == _TARGET_SECTION
            )
            after_final_target = next(
                section
                for section in after_snapshot.sections
                if section.key == _TARGET_SECTION
            )
            assert before_final_target.markdown != after_final_target.markdown
            for snapshot in (before_snapshot, after_snapshot):
                for section in snapshot.sections:
                    for claim in section.claims:
                        if claim.label.value != "pending":
                            assert claim.evidence_ids
                        assert set(claim.evidence_ids) <= known_evidence_ids
                    assert set(section.evidence_ids) <= known_evidence_ids

            for section_key in CANONICAL_SECTION_KEYS:
                packet = _latest_packet(session, task_id, section_key)
                assert packet.evidence
                assert {item.evidence_id for item in packet.evidence} <= known_evidence_ids
                draft_rows = _section_stage_rows(session, task_id, section_key)
                assert draft_rows and draft_rows[-1].structured_output is not None
                draft = NarrativeSectionDraft.model_validate(draft_rows[-1].structured_output)
                assert any(
                    anchor.label.value != "pending"
                    and anchor.evidence_ids
                    and set(anchor.evidence_ids) <= known_evidence_ids
                    for anchor in draft.claim_anchors
                )

            route_counts = _stage_route_counts(session, task_id)
            assert _EXPECTED_ROUTES <= set(route_counts)
            assert all(route_counts[route] >= 1 for route in _EXPECTED_ROUTES)
            assert all(
                row.model_profile_id == configured_profile_ids[row.logical_route]
                for row in _report_stage_rows(session, task_id)
                if row.logical_route in configured_profile_ids
            )
            assert gateway.phase_calls["full"] >= 13
            assert gateway.phase_calls["targeted"] >= 5
            assert gateway.phase_calls["idempotent_reuse"] == 0
            assert gateway.total_calls <= _LOGICAL_CALL_BUDGET
            if gateway.phase_calls["full"] <= 14 and gateway.phase_calls["targeted"] == 5:
                assert 13 <= gateway.phase_calls["full"] <= 14
            assert all(
                profile_id == configured_profile_ids[route]
                for route, profile_id in gateway.calls
            )
    except Exception as exc:
        failure_code = classify_live_failure(exc)
        failure_stage = (
            "deterministic_validation"
            if failure_code == "DETERMINISTIC_QUALITY_GATE"
            else stages.last_stage if stages is not None else "setup"
        )
        _write_failure_artifacts(
            gateway,
            stages,
            exc,
            context=context,
            artifacts=artifacts,
        )
        pytest.fail(
            "live reader-report acceptance stopped at "
            f"{failure_stage}: {failure_code}"
        )

    assert before_snapshot is not None and after_snapshot is not None and gateway is not None
    write_live_acceptance_artifacts(
        _LIVE_ARTIFACT_DIR,
        call_summary={
            "route_profile_call_counts": [
                {"route": route, "profile_id": profile_id, "call_count": count}
                for (route, profile_id), count in sorted(gateway.calls.items())
            ],
            "total_calls": gateway.total_calls,
            "http_max_retries": gateway._delegate.max_retries,
            "counts_are_logical_calls": True,
            "logical_call_budget": _LOGICAL_CALL_BUDGET,
            "phase_call_deltas": dict(gateway.phase_calls),
            "phase_route_deltas": {
                phase: {
                    route: count
                    for (recorded_phase, route), count in gateway.phase_routes.items()
                    if recorded_phase == phase
                }
                for phase in gateway.phase_calls
            },
        },
        snapshot_summary={
            "snapshot_versions": [before_snapshot.version, after_snapshot.version],
            "quality": {"evaluator_version": "deterministic-v1", "deterministic_gate_passed": True},
            "phase_stage_deltas": {
                "full": full_stage_delta,
                "targeted": targeted_stage_delta,
                "idempotent_reuse": reuse_stage_delta,
            },
        },
        report_before=before_snapshot.markdown,
        report_after=after_snapshot.markdown,
        acceptance_note="Live acceptance completed: one full Chinese report, one targeted depth revision, and one idempotent reuse check.",
    )
