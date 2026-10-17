"""Record a report-recovery decision. Approval does not start model calls."""

from __future__ import annotations

import hashlib
import json
from datetime import timezone
from uuid import uuid4

from sqlmodel import Session, select

from ..models.enums import TaskStatus
from ..models.execution_control import InterruptKind, InterruptStatus
from ..models.report_recovery import (
    ExecutionContext,
    ReportRecoveryDecision,
    ReportRecoveryRequest,
)
from ..services.report_context import source_fingerprint
from ..services.report_generation_failure import unknown_charge_pending
from ..services.state_machine import can_transition, ensure_transition
from ..storage.repositories import PendingInterruptRepository, TaskRepository
from ..storage.tables import (
    ExecutionBoundaryTable,
    ReportRecoveryRequestTable,
)


class RecoveryWindowHalt(Exception):
    """Stop one recovery step. The task status stays where the last commit left it."""

    def __init__(self, window: str) -> None:
        super().__init__(window)
        self.window = window


class ReportRecoveryError(Exception):
    def __init__(self, code: str, message: str, *, status_code: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def report_recovery_interrupt_payload(
    *,
    interrupt_id: str,
    plan_version: int,
    manifest_fingerprint: str,
) -> dict[str, str | int]:
    return {
        "kind": "report_recovery",
        "interrupt_id": interrupt_id,
        "reason": "report generation needs an approved retry",
        "required_action": "approve a bounded retry or return to the plan",
        "plan_version": plan_version,
        "manifest_fingerprint": manifest_fingerprint,
    }


class ReportRecoveryService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.fail_window: str | None = None

    def open_wait(
        self,
        task_id: str,
        *,
        plan_version: int,
        manifest_fingerprint: str,
        failure_code: str = "MODEL_OUTCOME_UNKNOWN",
        failure_data: dict | None = None,
        stage_id: str | None = None,
    ) -> str:
        """Move EXECUTING to the legal approval path and record the boundary."""
        task_repo = TaskRepository(self.session)
        task = task_repo.get(task_id)
        if task is None:
            raise ReportRecoveryError("RECOVERY_NOT_FOUND", "task not found", status_code=404)
        if task.status is TaskStatus.EXECUTING and can_transition(
            TaskStatus.EXECUTING, TaskStatus.REPLANNING
        ):
            ensure_transition(TaskStatus.EXECUTING, TaskStatus.REPLANNING)
            task_repo.update_status(task_id, TaskStatus.REPLANNING)
            task = task_repo.get(task_id)
        if task is not None and task.status is TaskStatus.REPLANNING:
            ensure_transition(TaskStatus.REPLANNING, TaskStatus.WAITING_USER_APPROVAL)
            task_repo.update_status(task_id, TaskStatus.WAITING_USER_APPROVAL)
        elif task is None or task.status is not TaskStatus.WAITING_USER_APPROVAL:
            raise ReportRecoveryError(
                "RECOVERY_NOT_AVAILABLE",
                "report recovery cannot open from the current task status",
            )
        interrupt = PendingInterruptRepository(self.session).request(
            task_id=task_id,
            node="report_writer",
            kind=InterruptKind.REPORT_RECOVERY,
            reason="report generation needs an approved retry",
            required_action="approve a bounded retry or return to the plan",
            risk="medium",
            idempotency_key=f"{task_id}:report-recovery:{uuid4().hex}",
            status=InterruptStatus.WAITING_USER,
        )
        self.session.add(
            ExecutionBoundaryTable(
                interrupt_id=interrupt.id,
                task_id=task_id,
                plan_version=plan_version,
                input_fingerprint=manifest_fingerprint,
                failure_code=failure_code,
                failure_data=_boundary_failure_data(failure_data, stage_id),
            )
        )
        self.session.commit()
        return interrupt.id

    def open_or_replace_wait(
        self,
        task_id: str,
        *,
        plan_version: int,
        manifest_fingerprint: str,
        failure_code: str = "MODEL_OUTCOME_UNKNOWN",
        failure_data: dict | None = None,
        stage_id: str | None = None,
    ) -> str:
        """Open a wait, or replace the approval that this resumed attempt just used."""
        active = PendingInterruptRepository(self.session).get_active(task_id)
        if (
            active is not None
            and active.kind is InterruptKind.REPORT_RECOVERY
            and active.status is InterruptStatus.RESUME_PENDING
        ):
            return self._replace_consumed_retry(
                task_id,
                active.id,
                plan_version=plan_version,
                manifest_fingerprint=manifest_fingerprint,
                failure_code=failure_code,
                failure_data=failure_data,
                stage_id=stage_id,
            )
        return self.open_wait(
            task_id,
            plan_version=plan_version,
            manifest_fingerprint=manifest_fingerprint,
            failure_code=failure_code,
            failure_data=failure_data,
            stage_id=stage_id,
        )

    def open_stuck_evidence_recovery(self, task_id: str) -> str | None:
        """Open a recovery decision for the EvidenceItem.evidence_id crash.

        That exception closed the operation as needs_review and never created
        an interrupt, so the workflow showed a step approval the API rejects.
        This does not start another model call.
        """
        from ..storage.repositories import PlanRepository
        from ..storage.tables import ResearchGenerationOperationTable
        from .report_generation_failure import recovery_manifest_fingerprint

        active = PendingInterruptRepository(self.session).get_active(task_id)
        if active is not None:
            return None
        operation = self.session.exec(
            select(ResearchGenerationOperationTable)
            .where(ResearchGenerationOperationTable.task_id == task_id)
            .where(ResearchGenerationOperationTable.target_kind.in_(["report", "section"]))
            .order_by(ResearchGenerationOperationTable.started_at.desc())
        ).first()
        summary = "" if operation is None else (operation.error_summary or "")
        if (
            operation is None
            or operation.status != "needs_review"
            or not (
                ("EvidenceItem" in summary and "evidence_id" in summary)
                or summary == "Generation failed; details were sanitized"
            )
        ):
            return None
        task = TaskRepository(self.session).get(task_id)
        if task is None or task.status is not TaskStatus.EXECUTING:
            return None
        plan_row = PlanRepository(self.session).get_latest_row(task_id)
        plan_version = int(plan_row.version) if plan_row is not None else 1
        fingerprint = recovery_manifest_fingerprint(
            task_id=task_id,
            plan_version=plan_version,
            stage_name="report_writer",
            section_key=None,
            input_fingerprint=operation.input_fingerprint or "",
            issue_fingerprint="stuck-report-crash",
            strategy="approved_retry",
            request_state="not_sent",
        )
        return self.open_wait(
            task_id,
            plan_version=plan_version,
            manifest_fingerprint=fingerprint,
            failure_code="MODEL_RETRYABLE_FAILURE",
            failure_data={"code": "MODEL_RETRYABLE_FAILURE", "request_state": "not_sent"},
        )

    def _replace_consumed_retry(
        self,
        task_id: str,
        old_id: str,
        *,
        plan_version: int,
        manifest_fingerprint: str,
        failure_code: str,
        failure_data: dict | None = None,
        stage_id: str | None = None,
    ) -> str:
        new = PendingInterruptRepository(self.session).handoff_resumed(
            old_id=old_id,
            task_id=task_id,
            node="report_writer",
            kind=InterruptKind.REPORT_RECOVERY,
            reason="report generation needs an approved retry",
            required_action="approve a bounded retry or return to the plan",
            risk="medium",
            idempotency_key=f"{task_id}:report-recovery:{uuid4().hex}",
        )
        task_repo = TaskRepository(self.session)
        task = task_repo.get(task_id)
        if task is not None and task.status is TaskStatus.EXECUTING:
            ensure_transition(TaskStatus.EXECUTING, TaskStatus.REPLANNING)
            task_repo.update_status(task_id, TaskStatus.REPLANNING)
            task = task_repo.get(task_id)
        if task is not None and task.status is TaskStatus.REPLANNING:
            ensure_transition(TaskStatus.REPLANNING, TaskStatus.WAITING_USER_APPROVAL)
            task_repo.update_status(task_id, TaskStatus.WAITING_USER_APPROVAL)
        self.session.add(
            ExecutionBoundaryTable(
                interrupt_id=new.id,
                task_id=task_id,
                plan_version=plan_version,
                input_fingerprint=manifest_fingerprint,
                failure_code=failure_code,
                failure_data=_boundary_failure_data(failure_data, stage_id),
            )
        )
        self.session.commit()
        return new.id

    def decide(self, task_id: str, request: ReportRecoveryRequest) -> ReportRecoveryDecision:
        payload_hash = _payload_hash(request)
        existing = self.session.exec(
            select(ReportRecoveryRequestTable).where(
                ReportRecoveryRequestTable.idempotency_key == request.idempotency_key
            )
        ).first()
        if existing is not None:
            if existing.payload_hash != payload_hash or existing.task_id != task_id:
                raise ReportRecoveryError(
                    "RECOVERY_CONFLICT",
                    "idempotency key was used for another recovery body",
                )
            return ReportRecoveryDecision.model_validate(existing.decision)

        request_id = uuid4().hex
        grant_id: str | None = None
        stored_budget = None
        task = TaskRepository(self.session).get(task_id)
        if task is None:
            raise ReportRecoveryError("RECOVERY_NOT_FOUND", "task not found", status_code=404)
        pending = PendingInterruptRepository(self.session).get_by_id(request.interrupt_id)
        if pending is None or pending.task_id != task_id:
            if task.status is TaskStatus.FAILED:
                raise ReportRecoveryError(
                    "RECOVERY_NOT_AVAILABLE",
                    "a failed task without a recovery interrupt cannot be revived",
                )
            raise ReportRecoveryError("RECOVERY_NOT_FOUND", "recovery interrupt not found", status_code=404)
        if pending.kind is not InterruptKind.REPORT_RECOVERY:
            raise ReportRecoveryError(
                "RECOVERY_CONFLICT",
                "ordinary step approval cannot approve this retry",
            )
        boundary = self.session.get(ExecutionBoundaryTable, pending.id)
        if boundary is None or (
            boundary.plan_version != request.expected_plan_version
            or boundary.input_fingerprint != request.expected_manifest_fingerprint
        ):
            raise ReportRecoveryError("RECOVERY_CONFLICT", "plan or manifest fingerprint is stale")
        if pending.status is not InterruptStatus.WAITING_USER:
            raise ReportRecoveryError(
                "RECOVERY_CONFLICT",
                "recovery interrupt is no longer waiting",
            )
        if request.action == "approve_retry":
            if request.approved_budget is None:
                raise ReportRecoveryError("RECOVERY_BUDGET_REQUIRED", "approved budget is required", status_code=422)
            _reconcile_completed_validation(self.session, boundary)
            _require_unknown_charge_ack(boundary, request)
            grant_id = _persist_recovery_grant(self.session, task_id, pending.id, boundary, request, request_id)
            stored_budget = request.approved_budget
            PendingInterruptRepository(self.session).mark_resume_pending(pending.id)
            ensure_transition(task.status, TaskStatus.PLAN_APPROVED)
            updated = TaskRepository(self.session).update_status(task_id, TaskStatus.PLAN_APPROVED)
            status = "resume_pending"
            task_status = updated.status.value if updated else task.status.value
            context = ExecutionContext(
                interrupt_id=pending.id,
                expected_plan_version=boundary.plan_version,
                expected_input_fingerprint=boundary.input_fingerprint,
            )
        elif request.action == "request_replan":
            if request.approved_budget is not None:
                raise ReportRecoveryError("RECOVERY_CONFLICT", "replan does not accept a budget")
            if can_transition(task.status, TaskStatus.REPLANNING):
                TaskRepository(self.session).update_status(task_id, TaskStatus.REPLANNING)
            status = "replan_required"
            task_status = TaskStatus.REPLANNING.value
            context = None
        elif request.action == "reject":
            PendingInterruptRepository(self.session).resolve(task_id, pending.idempotency_key)
            if can_transition(task.status, TaskStatus.FAILED):
                TaskRepository(self.session).update_status(task_id, TaskStatus.FAILED)
            status = "rejected"
            task_status = TaskStatus.FAILED.value
            context = None
        else:
            if request.approved_budget is None:
                raise ReportRecoveryError("RECOVERY_BUDGET_REQUIRED", "bounded report budget is required", status_code=422)
            _require_unknown_charge_ack(boundary, request)
            grant_id = _persist_recovery_grant(self.session, task_id, pending.id, boundary, request, request_id)
            stored_budget = request.approved_budget
            PendingInterruptRepository(self.session).mark_resume_pending(pending.id)
            ensure_transition(task.status, TaskStatus.PLAN_APPROVED)
            TaskRepository(self.session).update_status(task_id, TaskStatus.PLAN_APPROVED)
            status = "resume_pending"
            task_status = TaskStatus.PLAN_APPROVED.value
            context = ExecutionContext(
                interrupt_id=pending.id,
                expected_plan_version=boundary.plan_version,
                expected_input_fingerprint=boundary.input_fingerprint,
            )
        decision = ReportRecoveryDecision(
            request_id=request_id,
            status=status,  # type: ignore[arg-type]
            task_status=task_status,
            requires_explicit_execute=status != "rejected",
            next_action="execute" if status == "resume_pending" else status,
            execution_context=context,
            approved_budget=stored_budget,
            grant_id=grant_id,
        )
        self.session.add(
            ReportRecoveryRequestTable(
                id=decision.request_id,
                task_id=task_id,
                interrupt_id=pending.id,
                idempotency_key=request.idempotency_key,
                payload_hash=payload_hash,
                decision=decision.model_dump(mode="json"),
            )
        )
        self.session.commit()
        if self.fail_window == "after_approval_commit":
            raise RecoveryWindowHalt("after_approval_commit")
        return decision


def _persist_recovery_grant(session, task_id: str, interrupt_id: str, boundary, request, request_id: str) -> str:
    """Store the approved numbers. The same approval does not mint a second grant."""
    from .report_budget import persist_grant_in_session

    assert request.approved_budget is not None
    return persist_grant_in_session(
        session,
        task_id=task_id,
        plan_version=boundary.plan_version,
        research_fingerprint=boundary.input_fingerprint,
        interrupt_id=interrupt_id,
        source_request_id=request_id,
        mode="recovery",
        max_logical_calls=request.approved_budget.max_logical_calls,
        max_transport_attempts=request.approved_budget.max_transport_attempts,
        max_wall_seconds=request.approved_budget.max_wall_seconds,
        acknowledge_unknown=request.acknowledge_possible_duplicate_charge,
    )


def _payload_hash(request: ReportRecoveryRequest) -> str:
    raw = json.dumps(request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def boundary_fingerprint(value: str) -> str:
    return source_fingerprint({"manifest": value})


def _boundary_failure_data(failure_data: dict | None, stage_id: str | None) -> dict | None:
    if failure_data is None and stage_id is None:
        return None
    payload = dict(failure_data or {})
    if stage_id and "stage_id" not in payload:
        payload["stage_id"] = stage_id
    return payload


def _require_unknown_charge_ack(boundary: ExecutionBoundaryTable, request: ReportRecoveryRequest) -> None:
    if unknown_charge_pending(
        failure_code=boundary.failure_code,
        failure_data=boundary.failure_data,
    ) and not request.acknowledge_possible_duplicate_charge:
        raise ReportRecoveryError(
            "RECOVERY_ACK_REQUIRED",
            "possible duplicate charge must be acknowledged",
            status_code=422,
        )


def _reconcile_completed_validation(session: Session, boundary: ExecutionBoundaryTable) -> bool:
    """Repair old untyped local-gate failures only with durable, complete proof.

    Called by explicit recovery POST, never by GET. Unknown transports and
    reservations, later work, or an absent validation record leave the old
    acknowledgement gate intact. The original failure is retained for audit.
    """
    from ..storage.tables import ReportGenerationStageTable, ReportTransportLedgerTable, ReportCallReservationTable
    from .report_generation_failure import failure_for_validation, failure_data_payload
    old = boundary.failure_data or {}
    if (boundary.failure_code != "UNKNOWN_LEGACY" or old.get("stage_name") != "report_writer"
            or old.get("logical_call_id") or old.get("stage_id")):
        return False
    stage = session.exec(select(ReportGenerationStageTable).where(
        ReportGenerationStageTable.task_id == boundary.task_id,
        ReportGenerationStageTable.plan_version == boundary.plan_version,
    ).order_by(ReportGenerationStageTable.updated_at.desc())).first()
    if (stage is None or stage.stage_name not in {"deterministic_validation", "deterministic_validation_final_repair"}
            or stage.status != "completed" or stage.logical_route != "deterministic"):
        return False
    raw_issues = (stage.structured_output or {}).get("issues", [])
    from .artifact_validation import ValidationIssue
    from .report_final_gate import current_publish_blockers
    try:
        blockers = current_publish_blockers([ValidationIssue.model_validate(i) for i in raw_issues])
    except (TypeError, ValueError):
        return False
    if not blockers:
        return False
    rows = session.exec(select(ReportTransportLedgerTable).where(
        ReportTransportLedgerTable.operation_key == stage.operation_key)).all()
    reservations = session.exec(select(ReportCallReservationTable).where(
        ReportCallReservationTable.operation_key == stage.operation_key,
        ~ReportCallReservationTable.stage_key.startswith("logical:"))).all()
    def utc(value):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    if (not rows or any(r.request_state not in {"not_sent", "response_recorded"}
            or utc(r.created_at) > utc(stage.updated_at) for r in rows)
            or any(r.state not in {"not_sent", "response_recorded"}
            or utc(r.created_at) > utc(stage.updated_at) for r in reservations)):
        return False
    failure = failure_for_validation([i.code for i in blockers], stage_name=stage.stage_name)
    boundary.failure_code = failure.code
    boundary.failure_data = {
        **failure_data_payload(failure, stage_id=stage.id),
        "reconciled_from": old,
        "reconciliation_proof": "completed_validation_and_resolved_transport_ledger",
    }
    session.add(boundary)
    return True
