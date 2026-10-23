"""Derive truthful report progress from durable operation and stage records."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

from sqlmodel import Session, select

from ..models.report_generation_stage import ReportGenerationStageStatus
from ..models.enums import TaskStatus
from ..models.report_progress import ReportGenerationProgress
from ..models.research_generation import GenerationOperationStatus
from ..models.report_v3 import CANONICAL_SECTION_KEYS
from .report_generation_failure import unknown_charge_pending
from ..storage.repositories import RepoCardRepository, TaskRepository
from ..storage.report_v3_repository import (
    ReportGenerationStageRepository,
    ReportQualityEvaluationRepository,
)
from ..models.repo_ingest import visible_ingest_stages
from ..storage.repo_ingest_tables import RepoIngestRecordTable
from ..storage.tables import (
    EvidenceTable,
    PendingInterruptTable,
    ReportSnapshotTable,
    ResearchGenerationOperationTable,
)
from ..workflows.nodes.comparison_builder import comparison_coverage


# 这些状态下任务已不可能仍在生成报告；此时仍未收尾的 operation 视为已终止。
_TERMINAL_TASK_STATUSES = {
    TaskStatus.FAILED,
    TaskStatus.REPORT_DRAFT,
    TaskStatus.REVIEW_REQUIRED,
    TaskStatus.DONE,
}


_SECTION_LABELS = {
    "conclusion": "核心结论",
    "problem_framing": "问题界定",
    "research_landscape": "研究全景",
    "method_comparison": "方法比较",
    "gaps_and_contradictions": "缺口与矛盾",
    "experiment_plan": "实验计划",
    "decision_path": "决策路径",
    "limitations_and_references": "局限与参考",
}

_PHASES = {
    "not_started": (0, "尚未开始", 0),
    "artifact_preparation": (1, "整理证据与科研产物", 4),
    "outline": (2, "规划教学型大纲", 10),
    "evidence_packets": (3, "建立章节证据边界", 18),
    "section_writing": (4, "分章节撰写", 25),
    "grounding": (5, "证据与教学复审", 58),
    "editing": (6, "全局编辑", 80),
    "final_validation": (7, "最终校验", 96),
    "completed": (8, "报告已生成", 100),
}

_STAGE_PHASE = {
    "outline_candidate": "outline",
    "outline_repair": "outline",
    "outline_finalization": "outline",
    "evidence_packet": "evidence_packets",
    "section_write": "section_writing",
    # write_first (P1-26) and slot (P1-27) flows
    "method_comparison_table_fill": "evidence_packets",
    "method_comparison_table_translate": "evidence_packets",
    "section_write_cited": "section_writing",
    "slot_build": "section_writing",
    "section_verbalize": "section_writing",
    "section_verbalize_repair": "section_writing",
    "claim_stance_check": "grounding",
    "final_polish": "editing",
    "targeted_rewrite": "editing",
    "section_verbalize_repair_batch": "section_writing",
    "claim_stance_recheck": "grounding",
    "section_support_regeneration": "grounding",
    "section_post_edit_support_regeneration": "editing",
    "grounding_review": "grounding",
    "section_grounding_regeneration": "grounding",
    "pedagogy_review": "grounding",
    "section_pedagogy_regeneration": "grounding",
    "constrained_editor": "editing",
    "grounding_review_post_edit": "editing",
    "section_post_edit_grounding_regeneration": "editing",
    "grounding_review_final": "editing",
    "section_final_validation_regeneration": "editing",
    "grounding_review_final_repair": "editing",
    "section_final_feedback_regeneration": "editing",
    "grounding_review_final_feedback": "editing",
    "deterministic_validation_final_feedback": "final_validation",
    "section_final_precise_regeneration": "editing",
    "grounding_review_final_precise": "editing",
    "deterministic_validation_final_precise": "final_validation",
    "final_sentence_correction": "editing",
    "grounding_review_final_sentences": "editing",
    "deterministic_validation_final_sentences": "final_validation",
    "deterministic_validation": "final_validation",
    "append_snapshot": "final_validation",
}

_SECTION_STAGE_RANGES = {
    "evidence_packet": (15, 25),
    "section_write": (25, 55),
    "section_write_cited": (25, 70),
    "section_verbalize": (30, 75),
    "section_verbalize_repair": (75, 78),
    "section_support_regeneration": (55, 58),
    "section_post_edit_support_regeneration": (82, 84),
    "section_grounding_regeneration": (58, 68),
    "section_pedagogy_regeneration": (70, 78),
    "section_post_edit_grounding_regeneration": (84, 93),
    "section_final_validation_regeneration": (94, 97),
    "section_final_feedback_regeneration": (94, 97),
    "section_final_precise_regeneration": (94, 97),
}

_SOURCE_GAP_CODES = {
    "EVIDENCE_INSUFFICIENT",
    "RESEARCH_QUESTION_UNSATISFIED",
    "APPROVED_OBJECT_COVERAGE_GAP",
}

_UNKNOWN_CHARGE_CODES = {"MODEL_OUTCOME_UNKNOWN", "UNKNOWN_LEGACY"}


_ACCOUNT_PROGRESS_COPY = {
    "MODEL_QUOTA_EXHAUSTED": (
        "模型账户余额不足，请充值后重试。报告生成已暂停，没有产生新版本。",
        "充值后点「已充值，重新生成」",
    ),
    "MODEL_AUTH_FAILED": (
        "模型服务认证失败（API Key 无效或无权限），请检查配置后重试。报告生成已暂停。",
        "修正 API Key 后点「已修正，重新生成」",
    ),
}


def account_failure_copy(code: str | None, failure_data: object = None) -> tuple[str, str] | None:
    if code in _ACCOUNT_PROGRESS_COPY:
        return _ACCOUNT_PROGRESS_COPY[code]
    issues = failure_data.get("issue_codes") if isinstance(failure_data, dict) else None
    for issue in issues or ():
        if issue in _ACCOUNT_PROGRESS_COPY:
            return _ACCOUNT_PROGRESS_COPY[issue]
    return None


def next_action_for_failure(code: str | None) -> str | None:
    if code in _ACCOUNT_PROGRESS_COPY:
        return _ACCOUNT_PROGRESS_COPY[code][1]
    if code in _SOURCE_GAP_CODES:
        return "补研究或批准有限报告"
    if code == "OPERATOR_REVIEW":
        return "需要新的输入或修复策略"
    if code in _UNKNOWN_CHARGE_CODES:
        return "确认费用后批准；批准不会开始执行"
    return None


def required_input_for_failure(code: str | None, *, repeated: bool) -> str | None:
    if not repeated:
        return None
    if code in _SOURCE_GAP_CODES or code == "OPERATOR_REVIEW":
        return "需要新的研究输入或修复策略，不能只重试同一问题。"
    return None


_FIXED_STAGE_PROGRESS = {
    "outline_candidate": 8,
    "outline_repair": 10,
    "outline_finalization": 12,
    "slot_build": 28,
    "claim_stance_check": 82,
    "final_polish": 86,
    "section_verbalize_repair_batch": 72,
    "claim_stance_recheck": 86,
    "grounding_review": 58,
    "pedagogy_review": 70,
    "constrained_editor": 80,
    "grounding_review_post_edit": 84,
    "grounding_review_final": 94,
    "grounding_review_final_repair": 98,
    "grounding_review_final_feedback": 98,
    "grounding_review_final_precise": 98,
    "final_sentence_correction": 98,
    "grounding_review_final_sentences": 98,
    "deterministic_validation": 97,
    "append_snapshot": 99,
}


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _rounded_minute(value: float) -> int:
    return max(60, int(round(value / 60.0)) * 60)


class ReportProgressService:
    def __init__(
        self,
        session: Session,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.session = session
        self._now = now or (lambda: datetime.now(timezone.utc))

    def _latest_operation(
        self,
        task_id: str,
    ) -> ResearchGenerationOperationTable | None:
        return self.session.exec(
            select(ResearchGenerationOperationTable)
            .where(ResearchGenerationOperationTable.task_id == task_id)
            .where(
                ResearchGenerationOperationTable.target_kind.in_(
                    ["report", "section"]
                )
            )
            .order_by(ResearchGenerationOperationTable.started_at.desc())
        ).first()

    def _task_status(self, task_id: str) -> TaskStatus | None:
        task = TaskRepository(self.session).get(task_id)
        return task.status if task is not None else None

    def _recovery_boundary(self, task_id: str):
        from ..models.execution_control import InterruptKind, InterruptStatus
        from ..storage.repositories import PendingInterruptRepository
        from ..storage.tables import ExecutionBoundaryTable

        pending = PendingInterruptRepository(self.session).get_active(task_id)
        if (
            pending is None
            or pending.kind is not InterruptKind.REPORT_RECOVERY
            or pending.status not in {
                InterruptStatus.WAITING_USER,
                InterruptStatus.RESUME_PENDING,
            }
        ):
            return None
        boundary = self.session.get(ExecutionBoundaryTable, pending.id)
        if boundary is None:
            return None
        if pending.status is InterruptStatus.RESUME_PENDING and self._task_status(task_id) is TaskStatus.EXECUTING:
            from .execution_start_intent import claimed_start_intent

            intent = claimed_start_intent(self.session, task_id, pending.id)
            if (intent is not None and intent.plan_version == boundary.plan_version
                and intent.input_fingerprint == boundary.input_fingerprint):
                return None
        return pending, boundary

    def _operation_snapshot_ready(self, operation: ResearchGenerationOperationTable) -> bool:
        if not operation.result_snapshot_id:
            return False
        row = self.session.get(ReportSnapshotTable, operation.result_snapshot_id)
        return row is not None and row.task_id == operation.task_id

    def _report_recovery_blocks_completion(self, task_id: str) -> bool:
        row = self.session.exec(
            select(PendingInterruptTable)
            .where(PendingInterruptTable.task_id == task_id)
            .where(PendingInterruptTable.kind == "report_recovery")
            .where(
                PendingInterruptTable.status.in_(
                    ["requested", "waiting_user", "resume_pending"]
                )
            )
        ).first()
        return row is not None

    def _with_recovery(self, progress: ReportGenerationProgress) -> ReportGenerationProgress:
        from ..models.report_progress import ReportRecoverySummary

        found = self._recovery_boundary(progress.task_id)
        if found is None:
            return self._apply_source_status(self._apply_candidate_blocker(progress))
        pending, boundary = found
        started = progress.started_at
        frozen_end = progress.updated_at or started
        elapsed = progress.elapsed_seconds
        if started is not None and frozen_end is not None:
            elapsed = max(
                0,
                int((_as_utc(frozen_end) - _as_utc(started)).total_seconds()),
            )
        from .report_operation_close import recovery_action_descriptors, recovery_allowed_actions

        failure_data = boundary.failure_data if isinstance(boundary.failure_data, dict) else None
        actions, ack = recovery_allowed_actions(
            failure_code=boundary.failure_code,
            failure_data=failure_data,
        )
        account_copy = account_failure_copy(boundary.failure_code, failure_data)
        updated = progress.model_copy(
            update={
                "recovery": ReportRecoverySummary(
                    interrupt_id=pending.id,
                    expected_plan_version=boundary.plan_version,
                    expected_manifest_fingerprint=boundary.input_fingerprint,
                    failure_code=boundary.failure_code,
                    allowed_actions=actions,
                    requires_unknown_charge_ack=ack,
                    available_actions=recovery_action_descriptors(
                        task_id=progress.task_id,
                        interrupt_id=pending.id,
                        plan_version=boundary.plan_version,
                        input_fingerprint=boundary.input_fingerprint,
                        actions=actions,
                        requires_ack=ack,
                    ),
                ),
                "elapsed_seconds": elapsed,
                "stage_elapsed_seconds": 0,
                "can_leave_page": False,
                "wait_state": "needs_review",
                "estimated_remaining_seconds_low": None,
                "estimated_remaining_seconds_high": None,
                "message": (
                    account_copy[0] if account_copy else "报告生成已暂停，等待决定后才能继续。"
                ),
                "next_action": (
                    account_copy[1]
                    if account_copy
                    else "确认费用后批准；批准不会开始执行"
                    if unknown_charge_pending(
                        failure_code=boundary.failure_code,
                        failure_data=boundary.failure_data,
                    )
                    else next_action_for_failure(boundary.failure_code)
                ),
                "required_input": required_input_for_failure(
                    boundary.failure_code,
                    repeated=self._repeated_recovery(progress.task_id),
                ),
            }
        )
        return self._apply_source_status(self._apply_candidate_blocker(updated))

    def _repeated_recovery(self, task_id: str) -> bool:
        rows = self.session.exec(
            select(PendingInterruptTable)
            .where(PendingInterruptTable.task_id == task_id)
            .where(PendingInterruptTable.kind == "report_recovery")
        ).all()
        return len(rows) >= 2

    def _blocker_reason(self, task_id: str) -> str | None:
        evaluation = ReportQualityEvaluationRepository(self.session).get_latest_for_task(task_id)
        if evaluation is not None and evaluation.blocking_issues:
            codes = [issue.code for issue in evaluation.blocking_issues]
            if any(
                code in _SOURCE_GAP_CODES or "EVIDENCE" in code or "SOURCE" in code
                for code in codes
            ):
                return "missing_sources"
            return "blocking_issue"
        snapshot = self.session.exec(
            select(ReportSnapshotTable)
            .where(ReportSnapshotTable.task_id == task_id)
            .order_by(ReportSnapshotTable.version.desc())
        ).first()
        if snapshot is not None and not bool(snapshot.reader_ready):
            return "reader_not_ready"
        return None

    def _apply_candidate_blocker(
        self,
        progress: ReportGenerationProgress,
    ) -> ReportGenerationProgress:
        if progress.status != "completed" and progress.progress_percent < 100:
            return progress
        reason = self._blocker_reason(progress.task_id)
        if reason is None:
            return progress
        message = progress.message
        if progress.recovery is None:
            if reason == "missing_sources":
                message = "当前候选缺少来源，不能标成完成。"
            elif reason == "reader_not_ready":
                message = "当前候选还不能阅读，不能标成完成。"
            else:
                message = "当前候选仍有阻断项，不能标成完成。"
        return progress.model_copy(
            update={
                "blocker_reason": reason,
                "progress_percent": min(progress.progress_percent, 99),
                "message": message,
            }
        )

    def _apply_source_status(
        self, progress: ReportGenerationProgress
    ) -> ReportGenerationProgress:
        return progress.model_copy(update=self._source_notes(progress.task_id))

    def _source_notes(self, task_id: str) -> dict[str, str | None]:
        return {
            "ingest_note": self._ingest_note(task_id),
            "literature_note": self._literature_note(task_id),
            "comparison_note": self._comparison_note(task_id),
        }

    def _ingest_note(self, task_id: str) -> str | None:
        rows = self.session.exec(
            select(RepoIngestRecordTable).where(RepoIngestRecordTable.task_id == task_id)
        ).all()
        for row in rows:
            view = visible_ingest_stages(row.stages or {})
            if any(item.get("status") == "folded" for item in view.values()):
                return "早期摄取子阶段没有单独完成记录，已被后续索引导出覆盖。"
        return None

    def _literature_note(self, task_id: str) -> str | None:
        rows = self.session.exec(
            select(EvidenceTable).where(EvidenceTable.task_id == task_id)
        ).all()
        gap = False
        embedding_failed = False
        other_partial = False
        for row in rows:
            data = row.evidence_data if isinstance(row.evidence_data, dict) else {}
            source = row.source_uri or data.get("source_uri")
            locator = data.get("locator") or row.locator
            if source == "web_research_gap" or locator == "fetched_pages":
                gap = True
            if locator == "web_research_embedding_failed":
                embedding_failed = True
            if (
                source == "web_research_partial"
                or locator == "web_research_partial"
                or locator == "web_research_context_unverified"
            ):
                other_partial = True
        if gap:
            return "调研调用已完成，但没有抓到可引用页面。"
        if embedding_failed:
            return "已保留返回的来源，但嵌入未完成，结论不能超过这些来源。"
        if other_partial:
            return "已返回来源，但检索正文未能核实。结论不能超过这些已返回来源。"
        return None

    def _comparison_note(self, task_id: str) -> str | None:
        task = TaskRepository(self.session).get(task_id)
        if task is None:
            return None
        cards = RepoCardRepository(self.session).list_by_task(task_id)
        if comparison_coverage(list(task.repo_urls), [card.repo_url for card in cards]) != "replan":
            return None
        return "批准的仓库还没有全部摄取完成，比较先停下来。"

    def get(self, task_id: str) -> ReportGenerationProgress:
        now = _as_utc(self._now())
        operation = self._latest_operation(task_id)
        if operation is None:
            return self._with_recovery(ReportGenerationProgress(
                task_id=task_id,
                status="not_started",
                phase="not_started",
                phase_label=_PHASES["not_started"][1],
                message="报告生成尚未开始。",
                progress_percent=0,
                phase_index=0,
                observed_at=now,
                wait_state="idle",
                can_leave_page=False,
            ))

        started_at = _as_utc(operation.started_at)
        stages = ReportGenerationStageRepository(
            self.session
        ).list_for_operation(operation.operation_key)
        latest = stages[-1] if stages else None
        # 任务已进入终态时，未收尾的 operation 不可能仍在运行（问题 2a 的历史
        # 遗留记录）。此时用阶段记录的最后更新时间作为计时终点，避免界面无限计时。
        abandoned = (
            operation.completed_at is None
            and self._task_status(task_id) in _TERMINAL_TASK_STATUSES
        )
        recovery_waiting = self._recovery_boundary(task_id) is not None
        if operation.completed_at is not None:
            operation_end = _as_utc(operation.completed_at)
        elif abandoned or recovery_waiting:
            operation_end = _as_utc(
                latest.updated_at if latest is not None else operation.started_at
            )
        else:
            operation_end = now
        elapsed_seconds = max(
            0,
            int((operation_end - started_at).total_seconds()),
        )

        snapshot_ready = self._operation_snapshot_ready(operation)
        recovery_blocks_completion = self._report_recovery_blocks_completion(task_id)
        if (
            operation.status == GenerationOperationStatus.COMPLETED.value
            and snapshot_ready
            and not recovery_blocks_completion
        ):
            return self._with_recovery(ReportGenerationProgress(
                task_id=task_id,
                status="completed",
                phase="completed",
                phase_label=_PHASES["completed"][1],
                message="最终报告已生成，可以进入报告页阅读。",
                progress_percent=100,
                phase_index=8,
                started_at=started_at,
                updated_at=operation_end,
                observed_at=now,
                elapsed_seconds=elapsed_seconds,
                wait_state="complete",
                can_leave_page=False,
            ))

        stage_needs_review = latest is not None and latest.status in {
            ReportGenerationStageStatus.FAILED,
            ReportGenerationStageStatus.NEEDS_REVIEW,
        }
        operation_needs_review = operation.status in {
            GenerationOperationStatus.NEEDS_REVIEW.value,
            GenerationOperationStatus.FAILED.value,
        } or (
            operation.status == GenerationOperationStatus.COMPLETED.value
            and not snapshot_ready
        )
        needs_review = stage_needs_review or operation_needs_review or abandoned

        phase = (
            _STAGE_PHASE.get(latest.stage_name, "artifact_preparation")
            if latest is not None
            else "artifact_preparation"
        )
        phase_index, phase_label, base_progress = _PHASES[phase]
        progress_percent = base_progress
        completed_items: int | None = None
        total_items: int | None = None
        if latest is not None and latest.stage_name in _SECTION_STAGE_RANGES:
            total_items = len(CANONICAL_SECTION_KEYS)
            completed_items = len({
                item.section_key
                for item in stages
                if item.stage_name == latest.stage_name
                and item.status is ReportGenerationStageStatus.COMPLETED
                and item.section_key in CANONICAL_SECTION_KEYS
            })
            low, high = _SECTION_STAGE_RANGES[latest.stage_name]
            progress_percent = min(99, low + round(
                (high - low) * completed_items / total_items
            ))
        elif latest is not None:
            progress_percent = _FIXED_STAGE_PROGRESS.get(
                latest.stage_name,
                base_progress,
            )
            if latest.status is ReportGenerationStageStatus.COMPLETED:
                progress_percent = min(99, progress_percent + 2)

        updated_at = (
            _as_utc(latest.updated_at)
            if latest is not None
            else started_at
        )
        stage_started_at = (
            _as_utc(latest.created_at)
            if latest is not None
            else started_at
        )
        stage_elapsed_seconds = max(
            0,
            int((now - stage_started_at).total_seconds()),
        )
        current_section_key = latest.section_key if latest is not None else None
        current_section_label = (
            _SECTION_LABELS.get(current_section_key)
            if current_section_key is not None
            else None
        )
        if needs_review:
            wait_state = "needs_review"
            message = "报告生成已暂停，需要检查当前阶段后再继续。"
            status = "needs_review"
            progress_percent = min(progress_percent, 99)
            estimate_low = None
            estimate_high = None
        else:
            status = "running"
            if latest is not None and latest.status is ReportGenerationStageStatus.RUNNING:
                if stage_elapsed_seconds >= 180:
                    wait_state = "long_running"
                elif stage_elapsed_seconds >= 30:
                    wait_state = "waiting_model"
                else:
                    wait_state = "active"
            else:
                wait_state = "active"
            if (
                latest is not None
                and "regeneration" in latest.stage_name
                and current_section_key == "experiment_plan"
            ):
                message = "正在修复实验计划"
            elif current_section_label:
                message = f"正在处理“{current_section_label}”章节。"
            elif wait_state == "long_running":
                message = "本阶段响应时间较长，系统仍在等待模型或执行受控重试。"
            else:
                message = "正在按已批准的科研工作流生成最终报告。"
            if progress_percent >= 10 and elapsed_seconds >= 30:
                projected = (
                    elapsed_seconds
                    * (100 - progress_percent)
                    / max(progress_percent, 1)
                )
                estimate_low = _rounded_minute(projected * 0.65)
                estimate_high = max(
                    estimate_low + 60,
                    _rounded_minute(projected * 1.6),
                )
            else:
                estimate_low = None
                estimate_high = None

        return self._with_recovery(ReportGenerationProgress(
            task_id=task_id,
            status=status,
            phase=phase,
            phase_label=phase_label,
            message=message,
            progress_percent=progress_percent,
            phase_index=phase_index,
            phase_completed_items=completed_items,
            phase_total_items=total_items,
            current_section_key=current_section_key,
            current_section_label=current_section_label,
            started_at=started_at,
            updated_at=updated_at,
            observed_at=now,
            elapsed_seconds=elapsed_seconds,
            stage_elapsed_seconds=stage_elapsed_seconds,
            estimated_remaining_seconds_low=estimate_low,
            estimated_remaining_seconds_high=estimate_high,
            wait_state=wait_state,
            can_leave_page=status == "running",
        ))
