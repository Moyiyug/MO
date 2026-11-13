"""ExecuteMode 执行引擎：LangGraph repo_ingest -> code_understanding。"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

logger = logging.getLogger("mo_api.execution")

from langgraph.types import Command
from langgraph.errors import GraphInterrupt
from sqlmodel import Session

from ..adapters.model_gateway.gateway import get_model_gateway
from ..adapters.paper_research import GPTResearcherAdapter, PaperQAAdapter
from ..adapters.repo_ingest import GitingestAdapter
from ..adapters.sandbox import SandboxRunner
from ..config import get_settings
from ..models.enums import NodeStatus, TaskStatus
from ..models.execution_control import InterruptKind, InterruptStatus
from ..models.report_recovery import ExecuteStartRequest
from ..storage.tables import ExecutionBoundaryTable
from .execution_start_intent import StartIntentConflict, claimed_start_intent, record_start_intent
from .report_recovery_service import RecoveryWindowHalt
from ..models.step_approval import STEP_REJECTED_REPLAN_REASON, capture_step_scope, public_step_scope
from ..models.events import NodeEvent
from ..models.task import TaskPermissions
from ..services.evidence_service import EvidenceService
from ..services.state_machine import InvalidTransitionError, ensure_transition
from ..services.task_service import TaskNotFoundError
from ..storage.db import get_engine
from ..storage.repositories import (
    ExecutionLeaseConflict,
    ExecutionLeaseRepository,
    EventRepository,
    PendingInterruptConflict,
    PendingInterruptRepository,
    ReportRepository,
    TaskRepository,
)
from ..storage.report_v3_repository import ReportSnapshotRepository
from ..storage.vector_store import TaskVectorStore
from ..workflows.execute_context import (
    ExecuteContext,
    clear_context,
    register_context,
)
from ..workflows.execute_graph import ensure_execute_graph
from ..workflows.graph_controller import GraphController
from ..workflows.state import MOState
from ..workflows.step_approval import SCOPE_CHANGED_REASON, StepApprovalChanged
from .event_bus import EventBus, get_event_bus


def _safe_interrupt_text(value: object, fallback: str) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()[:300]
    return fallback


def _interrupt_payload(snapshot: Any) -> dict[str, Any]:
    for paused in getattr(snapshot, "tasks", None) or ():
        for item in getattr(paused, "interrupts", None) or ():
            value = getattr(item, "value", None)
            if isinstance(value, dict):
                return value
    return {}


def interrupt_kind_from_payload(payload: dict[str, Any]) -> InterruptKind:
    raw = payload.get("kind")
    if raw is None:
        return InterruptKind.STEP_APPROVAL
    kinds = {
        "step_approval": InterruptKind.STEP_APPROVAL,
        "replan": InterruptKind.REPLAN,
        "report_recovery": InterruptKind.REPORT_RECOVERY,
    }
    if raw not in kinds:
        raise ExecutionConflictError("unknown interrupt kind")
    return kinds[raw]


def _whitelist_interrupt(snapshot: Any, node: str) -> dict[str, str]:
    """Copy only safe interrupt fields. Never persist paths, secrets, or stacks."""
    payload: dict[str, Any] = {}
    for task in getattr(snapshot, "tasks", None) or ():
        for item in getattr(task, "interrupts", None) or ():
            value = getattr(item, "value", None)
            if isinstance(value, dict):
                payload = value
                break
    code = payload.get("reason") if isinstance(payload.get("reason"), str) else ""
    action = payload.get("required_action") if isinstance(payload.get("required_action"), str) else ""
    if code == "EMBEDDING_MODEL_CACHE_MISSING":
        action = action or "停止并由部署者预置本地模型缓存"
    elif "费用" in code or code == "CARD_RESULT_UNKNOWN":
        action = action or "明确批准后才允许新的一次调用"
    if not code:
        code = f"workflow node {node} requires user approval"
    if not action:
        action = "approve or reject the workflow step"
    return {"reason": code[:200], "required_action": action[:200], "risk": "medium"}


def _resolve_step_node_id(session: Session, task_id: str, step_id: str) -> str:
    """Map a plan step id (``step_repo_ingest``) to its workflow node id."""
    from ..storage.repositories import PlanRepository

    try:
        plan = PlanRepository(session).get_latest_by_task(task_id)
    except Exception:
        return step_id
    for step in getattr(plan, "proposed_steps", None) or ():
        if getattr(step, "id", None) == step_id and getattr(step, "node_id", None):
            return str(step.node_id)
    return step_id


class ExecutionConflictError(Exception):
    """执行状态冲突（如无等待审批的节点）。"""


def inspect_checkpoint_copy(path: str) -> str:
    """Read a checkpoint file. A damaged copy is not an automatic resume."""
    uri = path.replace("\\", "/")
    try:
        connection = sqlite3.connect(f"file:{uri}?mode=ro", uri=True)
    except sqlite3.Error:
        return "unrecoverable"
    try:
        try:
            row = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='checkpoints'"
            ).fetchone()
        except sqlite3.DatabaseError:
            return "unrecoverable"
    finally:
        connection.close()
    if row is None:
        return "unrecoverable"
    return "readable"


class ExecutionService:
    _LEASE_TTL_SECONDS = 60
    _LEASE_HEARTBEAT_SECONDS = 20

    def __init__(self, event_bus: EventBus) -> None:
        self.event_bus = event_bus
        self._owner_id = uuid.uuid4().hex
        self._background_tasks: dict[str, asyncio.Task[None]] = {}
        self._resume_handoffs: dict[str, asyncio.Task[None]] = {}
        self._deferred_reconciliations: dict[str, asyncio.Task[None]] = {}
        self._pause_events: dict[str, asyncio.Event] = {}
        # Local caches only. SQL leases/interrupts are the control-plane truth.
        self._running: set[str] = set()
        self._pending_interrupt: dict[str, str] = {}
        self._start_lock = asyncio.Lock()
        self._resumed_report_boundaries: list[str] = []
        self._last_report_resume: dict[str, object] | None = None
        self.recovery_fail_window: str | None = None
        self._unrecoverable_checkpoints: list[str] = []

    async def start(
        self,
        task_id: str,
        start_request: ExecuteStartRequest | None = None,
    ) -> TaskStatus:
        async with self._start_lock:
            with Session(get_engine()) as session:
                task_repo = TaskRepository(session)
                task = task_repo.get(task_id)
                if task is None:
                    raise TaskNotFoundError(task_id)
                pending = PendingInterruptRepository(session).get_active(task_id)
                budget_id = self._require_start_intent(
                    session, task_id, pending, start_request
                )
                if (
                    task.status is not TaskStatus.EXECUTING
                    and task.status is not TaskStatus.PLAN_APPROVED
                ):
                    raise InvalidTransitionError(
                        f"cannot execute from status {task.status.value}"
                    )
                if budget_id is not None:
                    from .report_budget import activate_grant_in_session

                    activate_grant_in_session(
                        session, budget_id, datetime.now(timezone.utc)
                    )
                if task.status is TaskStatus.EXECUTING:
                    session.commit()
                    status = task.status
                else:
                    ensure_transition(TaskStatus.PLAN_APPROVED, TaskStatus.EXECUTING)
                    updated = task_repo.update_status(task_id, TaskStatus.EXECUTING)
                    assert updated is not None
                    status = updated.status
            if self.recovery_fail_window == "after_execute_intent":
                raise RecoveryWindowHalt("after_execute_intent")
            if pending is None:
                self._schedule_run(task_id)
            elif (
                pending.kind is InterruptKind.REPORT_RECOVERY
                and pending.status is InterruptStatus.RESUME_PENDING
            ):
                self._schedule_report_recovery(task_id, start_request)
            elif (
                pending.kind is InterruptKind.REPLAN
                and pending.status is InterruptStatus.RESUME_PENDING
            ):
                await self.resume_after_replan(task_id)
            return status

    def _require_start_intent(self, session, task_id: str, pending, start_request) -> str | None:
        from ..services.report_context import source_fingerprint
        from ..storage.repositories import PlanRepository
        from .report_budget import (
            INITIAL_MAX_LOGICAL_CALLS,
            INITIAL_MAX_TRANSPORT_ATTEMPTS,
            INITIAL_MAX_WALL_SECONDS,
            grant_id_for_interrupt,
            persist_grant_in_session,
        )

        if pending is not None and pending.kind in {
            InterruptKind.REPLAN,
            InterruptKind.REPORT_RECOVERY,
        }:
            if pending.status is not InterruptStatus.RESUME_PENDING:
                raise ExecutionConflictError("approved recovery is required before execute")
            if (
                start_request is None
                or not start_request.idempotency_key
                or start_request.interrupt_id != pending.id
                or start_request.expected_plan_version is None
                or not start_request.expected_input_fingerprint
            ):
                raise ExecutionConflictError("explicit execute fields are required")
            boundary = session.get(ExecutionBoundaryTable, pending.id)
            if (
                boundary is None
                or boundary.plan_version != start_request.expected_plan_version
                or boundary.input_fingerprint != start_request.expected_input_fingerprint
            ):
                raise ExecutionConflictError("execute fingerprint does not match the approval")
            budget_id = None
            if pending.kind is InterruptKind.REPORT_RECOVERY:
                budget_id = grant_id_for_interrupt(session, pending.id)
            else:
                budget_id = persist_grant_in_session(
                    session,
                    task_id=task_id,
                    plan_version=boundary.plan_version,
                    research_fingerprint=boundary.input_fingerprint,
                    interrupt_id=pending.id,
                    source_request_id=f"{pending.id}:replan",
                    mode="replan",
                    max_logical_calls=INITIAL_MAX_LOGICAL_CALLS,
                    max_transport_attempts=INITIAL_MAX_TRANSPORT_ATTEMPTS,
                    max_wall_seconds=INITIAL_MAX_WALL_SECONDS,
                    acknowledge_unknown=False,
                )
            try:
                record_start_intent(
                    session,
                    task_id=task_id,
                    plan_version=boundary.plan_version,
                    interrupt_id=pending.id,
                    input_fingerprint=boundary.input_fingerprint,
                    idempotency_key=start_request.idempotency_key,
                    approved_budget_id=budget_id,
                )
            except StartIntentConflict as exc:
                raise ExecutionConflictError(str(exc)) from exc
            return budget_id
        if pending is not None:
            return None
        plan_row = PlanRepository(session).get_latest_row(task_id)
        version = int(plan_row.version) if plan_row is not None else 1
        fingerprint = source_fingerprint({"task_id": task_id, "plan_version": version})
        key = (
            start_request.idempotency_key
            if start_request is not None and start_request.idempotency_key
            else f"{task_id}:initial:{version}"
        )
        budget_id = persist_grant_in_session(
            session,
            task_id=task_id,
            plan_version=version,
            research_fingerprint=fingerprint,
            interrupt_id=None,
            source_request_id=f"{task_id}:initial-plan:{version}",
            mode="initial",
            max_logical_calls=INITIAL_MAX_LOGICAL_CALLS,
            max_transport_attempts=INITIAL_MAX_TRANSPORT_ATTEMPTS,
            max_wall_seconds=INITIAL_MAX_WALL_SECONDS,
            acknowledge_unknown=False,
        )
        try:
            record_start_intent(
                session,
                task_id=task_id,
                plan_version=version,
                interrupt_id=None,
                input_fingerprint=fingerprint,
                idempotency_key=key,
                approved_budget_id=budget_id,
            )
        except StartIntentConflict as exc:
            raise ExecutionConflictError(str(exc)) from exc
        return budget_id

    @asynccontextmanager
    async def _registered_context(self, task_id: str):
        """One register/clear lifecycle for execute, resume, and recovery."""
        if self.recovery_fail_window == "before_context":
            raise RecoveryWindowHalt("before_context")
        session = Session(get_engine())
        try:
            context = self._build_execute_context(task_id, session)
            if self.recovery_fail_window:
                context.report_fail_window = self.recovery_fail_window
            register_context(task_id, context)
            yield session
        finally:
            clear_context(task_id)
            session.close()

    def _schedule_report_recovery(self, task_id: str, start_request) -> None:
        resume_value = {
            "kind": "report_recovery",
            "recovery_request_id": None if start_request is None else start_request.idempotency_key,
            "start_intent_id": None if start_request is None else start_request.idempotency_key,
        }
        self._last_report_resume = resume_value
        self._resumed_report_boundaries.append(task_id)
        self._background_tasks[task_id] = asyncio.create_task(
            self._resume_report_boundary(task_id, resume_value)
        )

    async def _resume_report_boundary(self, task_id: str, resume_value: dict[str, object]) -> None:
        try:
            graph = await ensure_execute_graph()
            config = self._graph_config(task_id)
            try:
                snapshot = await graph.aget_state(config)
            except Exception:
                self._unrecoverable_checkpoints.append(task_id)
                return
            if not getattr(snapshot, "values", None):
                raise ExecutionConflictError(
                    f"task {task_id} has no durable execution checkpoint"
                )
            nxt = tuple(getattr(snapshot, "next", ()) or ())
            if nxt and "report_writer" not in nxt:
                raise ExecutionConflictError(
                    f"task {task_id} report recovery is not at the report boundary"
                )
            async with self._registered_context(task_id):
                # Older retries could consume the interrupt and leave a terminal
                # checkpoint without a report. The durable approved start intent
                # authorizes re-entering only the report node; resume alone is a
                # no-op at END and would leave the task EXECUTING forever.
                command = Command(resume=resume_value)
                if not nxt:
                    # Persist a fresh report task so a new interrupt is durable;
                    # a transient goto can retain consumed interrupt writes.
                    await GraphController(graph, config).reenter_report_node()
                    command = None
                await self._stream_graph(
                    task_id,
                    graph,
                    command,
                    config,
                )
        except RecoveryWindowHalt:
            raise
        except ExecutionConflictError:
            raise
        except Exception as exc:
            logger.exception("report recovery failed for task %s", task_id)
            await self._fail_task(task_id, "report_writer", str(exc)[:500])

    async def approve_step(
        self, task_id: str, step_id: str, approved: bool, *,
        interrupt_id: str | None = None, approval_fingerprint: str | None = None,
    ) -> None:
        with Session(get_engine()) as session:
            pending_repo = PendingInterruptRepository(session)
            pending = pending_repo.get_active(task_id)
            # Accept either the workflow node id (``repo_ingest``) or the plan
            # step id the UI shows (``step_repo_ingest``).
            step_id = _resolve_step_node_id(session, task_id, step_id)
        if (
            pending is None
            or pending.kind is not InterruptKind.STEP_APPROVAL
            or pending.node != step_id
        ):
            raise ExecutionConflictError(
                f"step {step_id} is not awaiting approval for task {task_id}"
            )

        if interrupt_id is not None and interrupt_id != pending.id:
            raise ExecutionConflictError("审批对象已改变，请刷新工作流后重新审阅")
        scope = public_step_scope(pending.approval_scope)
        if approved and (not interrupt_id or scope is None or approval_fingerprint != scope.fingerprint):
            raise ExecutionConflictError("请在工作流中审阅当前完整审批对象后批准")

        with Session(get_engine()) as session:
            try:
                PendingInterruptRepository(session).decide_step(
                    pending.id,
                    approved=approved,
                    replan_reason=STEP_REJECTED_REPLAN_REASON if not approved else None,
                )
            except PendingInterruptConflict as exc:
                raise ExecutionConflictError(str(exc)) from exc
        self._pending_interrupt.pop(task_id, None)
        if not approved:
            await self._publish_node(
                task_id,
                step_id,
                NodeStatus.FAILED,
                error_message=f"节点 {step_id} 被用户拒绝",
                logs=[f"node {step_id} rejected by user"],
            )
            return

        current_run = self._background_tasks.get(task_id)
        if current_run is not None and not current_run.done():
            self._queue_resume_handoff(task_id, current_run)
            return
        if not self._schedule_run(task_id, resume=True):
            self._defer_until_current_lease(task_id)
            logger.info(
                "approved step remains resume_pending until the current lease releases for task %s",
                task_id,
            )

    def _queue_resume_handoff(
        self,
        task_id: str,
        current_run: asyncio.Task[None],
    ) -> None:
        existing = self._resume_handoffs.get(task_id)
        if existing is not None and not existing.done():
            return
        self._resume_handoffs[task_id] = asyncio.create_task(
            self._resume_after_run(task_id, current_run)
        )

    async def _resume_after_run(
        self,
        task_id: str,
        current_run: asyncio.Task[None],
    ) -> None:
        try:
            with contextlib.suppress(Exception):
                await current_run
            if not self._schedule_run(task_id, resume=True):
                logger.warning(
                    "approved step remains resume_pending after lease conflict for task %s",
                    task_id,
                )
                self._defer_until_current_lease(task_id)
        finally:
            self._resume_handoffs.pop(task_id, None)

    def _schedule_run(self, task_id: str, *, resume: bool = False) -> bool:
        existing = self._background_tasks.get(task_id)
        if existing is not None and not existing.done():
            return False
        if not self._acquire_run_lease(task_id, resume_step=resume):
            return False
        self._launch_owned_run(task_id, resume=resume)
        return True

    def _acquire_run_lease(
        self,
        task_id: str,
        *,
        resume_step: bool = False,
    ) -> bool:
        with Session(get_engine()) as session:
            task = TaskRepository(session).get(task_id)
            if task is None or task.status is not TaskStatus.EXECUTING:
                return False
            if resume_step:
                pending = PendingInterruptRepository(session).get_active(task_id)
                if (
                    pending is None
                    or pending.kind is not InterruptKind.STEP_APPROVAL
                    or pending.status is not InterruptStatus.RESUME_PENDING
                ):
                    return False
            try:
                ExecutionLeaseRepository(session).acquire(
                    task_id,
                    self._owner_id,
                    ttl_seconds=self._LEASE_TTL_SECONDS,
                )
            except ExecutionLeaseConflict:
                return False

        return True

    def _launch_owned_run(self, task_id: str, *, resume: bool = False) -> None:
        task = asyncio.create_task(self._run_owned(task_id, resume=resume))
        self._background_tasks[task_id] = task
        self._running.add(task_id)

    async def _run_owned(self, task_id: str, *, resume: bool) -> None:
        runner = asyncio.create_task(
            self._resume(task_id) if resume else self._run(task_id)
        )
        heartbeat = asyncio.create_task(self._heartbeat_lease(task_id))
        try:
            done, _ = await asyncio.wait(
                {runner, heartbeat},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if heartbeat in done and runner not in done:
                logger.warning(
                    "execution runner cancelled after lease loss for task %s",
                    task_id,
                )
                runner.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await runner
            else:
                await runner
        finally:
            if not runner.done():
                runner.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await runner
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat
            with Session(get_engine()) as session:
                try:
                    ExecutionLeaseRepository(session).release(
                        task_id, self._owner_id
                    )
                except ExecutionLeaseConflict:
                    logger.warning(
                        "execution lease ownership changed before release for task %s",
                        task_id,
                    )
            self._running.discard(task_id)
            self._background_tasks.pop(task_id, None)

    async def _heartbeat_lease(self, task_id: str) -> bool:
        while True:
            await asyncio.sleep(self._LEASE_HEARTBEAT_SECONDS)
            with Session(get_engine()) as session:
                try:
                    ExecutionLeaseRepository(session).renew(
                        task_id,
                        self._owner_id,
                        ttl_seconds=self._LEASE_TTL_SECONDS,
                    )
                except ExecutionLeaseConflict:
                    logger.warning("execution lease heartbeat lost for task %s", task_id)
                    return False

    async def reconcile_startup(self) -> list[str]:
        await self._repair_report_operation_projections()
        with Session(get_engine()) as session:
            tasks = TaskRepository(session).list_by_statuses(
                {
                    TaskStatus.EXECUTING,
                    TaskStatus.PLAN_APPROVED,
                    TaskStatus.WAITING_USER_APPROVAL,
                }
            )
            task_repo = TaskRepository(session)
            pending_repo = PendingInterruptRepository(session)
            lease_repo = ExecutionLeaseRepository(session)
            recoverable: list[str] = []
            resume_replans: list[str] = []
            resume_steps: list[str] = []
            resume_recoveries: list[tuple[str, ExecuteStartRequest]] = []
            waiting_interrupts: list[str] = []
            closed_reports: list[str] = []
            for task in tasks:
                pending = pending_repo.get_active(task.task_id)

                # Repair the approval saga if the process died between the
                # individually durable plan/interrupt/task writes.
                current_status = task.status
                if (
                    pending is not None
                    and pending.kind in {InterruptKind.REPLAN, InterruptKind.REPORT_RECOVERY}
                    and pending.status is InterruptStatus.RESUME_PENDING
                ):
                    if current_status is TaskStatus.WAITING_USER_APPROVAL:
                        ensure_transition(current_status, TaskStatus.PLAN_APPROVED)
                        task_repo.update_status(task.task_id, TaskStatus.PLAN_APPROVED)
                        current_status = TaskStatus.PLAN_APPROVED
                    intent = claimed_start_intent(session, task.task_id, pending.id)
                    if current_status is not TaskStatus.EXECUTING or intent is None:
                        continue
                    if pending.kind is InterruptKind.REPORT_RECOVERY:
                        resume_recoveries.append(
                            (
                                task.task_id,
                                ExecuteStartRequest(
                                    idempotency_key=intent.idempotency_key,
                                    expected_plan_version=intent.plan_version,
                                    interrupt_id=intent.interrupt_id,
                                    expected_input_fingerprint=intent.input_fingerprint,
                                ),
                            )
                        )
                        continue

                if current_status is not TaskStatus.EXECUTING:
                    continue

                if pending is not None:
                    if (
                        pending.kind is InterruptKind.REPLAN
                        and pending.status is InterruptStatus.RESUME_PENDING
                    ):
                        resume_replans.append(task.task_id)
                    elif (
                        pending.kind is InterruptKind.STEP_APPROVAL
                        and pending.status is InterruptStatus.RESUME_PENDING
                    ):
                        resume_steps.append(task.task_id)
                    elif pending.status in {
                        InterruptStatus.REQUESTED,
                        InterruptStatus.WAITING_USER,
                    }:
                        waiting_interrupts.append(task.task_id)
                    continue
                if self._open_stuck_report_recovery(session, task.task_id):
                    waiting_interrupts.append(task.task_id)
                    continue
                if self._report_attempt_closed(session, task.task_id):
                    closed_reports.append(task.task_id)
                    continue
                recoverable.append(task.task_id)

            runnable = set(
                recoverable
                + resume_replans
                + resume_steps
                + [task_id for task_id, _request in resume_recoveries]
            )
            blocked: set[str] = set()
            now = datetime.now(timezone.utc)
            for task_id in list(runnable) + closed_reports:
                lease = lease_repo.get(task_id)
                if (
                    lease is not None
                    and lease.owner_id != self._owner_id
                    and lease.expires_at > now
                ):
                    self._defer_reconciliation(task_id, lease.expires_at)
                    blocked.add(task_id)

        scheduled: list[str] = []
        for task_id in closed_reports:
            if task_id in blocked:
                continue
            self._park_closed_report(task_id)
        for task_id in waiting_interrupts:
            await self._repair_waiting_interrupt(task_id)
        for task_id in resume_replans:
            if task_id in blocked:
                continue
            await self.resume_after_replan(task_id)
            scheduled.append(task_id)
        for task_id, start_request in resume_recoveries:
            if task_id in blocked:
                continue
            self._schedule_report_recovery(task_id, start_request)
            scheduled.append(task_id)
        for task_id in resume_steps:
            if task_id in blocked:
                continue
            if await self._recover_approved_step(task_id):
                scheduled.append(task_id)
        for task_id in recoverable:
            if task_id in blocked:
                continue
            if self._schedule_run(task_id):
                scheduled.append(task_id)
        return scheduled

    def _report_attempt_closed(self, session: Session, task_id: str) -> bool:
        from .report_operation_close import report_attempt_closed

        return report_attempt_closed(session, task_id)

    def _open_stuck_report_recovery(self, session: Session, task_id: str) -> bool:
        """Give the evidence-id crash a real recovery decision. Does not rerun it."""
        from .report_recovery_service import ReportRecoveryError, ReportRecoveryService

        try:
            opened = ReportRecoveryService(session).open_stuck_evidence_recovery(task_id)
        except ReportRecoveryError:
            logger.warning("stuck report recovery could not open for task %s", task_id)
            return False
        return opened is not None

    def _park_closed_report(self, task_id: str) -> None:
        """Leave a finished report attempt waiting. Another execute needs approval."""
        with Session(get_engine()) as session:
            task_repo = TaskRepository(session)
            task = task_repo.get(task_id)
            if task is None or task.status is not TaskStatus.EXECUTING:
                return
            ensure_transition(TaskStatus.EXECUTING, TaskStatus.REPLANNING)
            task_repo.update_status(task_id, TaskStatus.REPLANNING)
            ensure_transition(TaskStatus.REPLANNING, TaskStatus.WAITING_USER_APPROVAL)
            task_repo.update_status(task_id, TaskStatus.WAITING_USER_APPROVAL)

    async def _repair_report_operation_projections(self) -> None:
        """Repair running projections that already have durable evidence.

        A live lease owned by someone else is left alone, including its events.
        """
        from .report_operation_close import reconcile_report_operation_projections

        now = datetime.now(timezone.utc)
        publish: list[str] = []
        with Session(get_engine()) as session:
            tasks = TaskRepository(session).list_by_statuses(
                {
                    TaskStatus.EXECUTING,
                    TaskStatus.PLAN_APPROVED,
                    TaskStatus.WAITING_USER_APPROVAL,
                }
            )
            lease_repo = ExecutionLeaseRepository(session)
            for task in tasks:
                lease = lease_repo.get(task.task_id)
                if (
                    lease is not None
                    and lease.owner_id != self._owner_id
                    and lease.expires_at > now
                ):
                    continue
                if reconcile_report_operation_projections(
                    session,
                    task_id=task.task_id,
                    now=now,
                ):
                    session.commit()
                publish.append(task.task_id)
        for task_id in publish:
            await self._publish_durable_report_writer(task_id)

    def _defer_reconciliation(
        self,
        task_id: str,
        expires_at: datetime,
    ) -> None:
        existing = self._deferred_reconciliations.get(task_id)
        if existing is not None and not existing.done():
            return
        delay_until_expiry = max(
            (expires_at - datetime.now(timezone.utc)).total_seconds(),
            0.0,
        )
        delay = min(delay_until_expiry, 0.25) + 0.05
        self._deferred_reconciliations[task_id] = asyncio.create_task(
            self._reconcile_after_delay(task_id, delay)
        )

    def _defer_until_current_lease(self, task_id: str) -> None:
        with Session(get_engine()) as session:
            lease = ExecutionLeaseRepository(session).get(task_id)
        if (
            lease is not None
            and lease.owner_id != self._owner_id
            and lease.expires_at > datetime.now(timezone.utc)
        ):
            self._defer_reconciliation(task_id, lease.expires_at)

    async def _reconcile_after_delay(self, task_id: str, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            self._deferred_reconciliations.pop(task_id, None)
            await self.reconcile_startup()
        finally:
            self._deferred_reconciliations.pop(task_id, None)

    async def _repair_waiting_interrupt(self, task_id: str) -> None:
        with Session(get_engine()) as session:
            pending_repo = PendingInterruptRepository(session)
            pending = pending_repo.get_active(task_id)
            if pending is None or pending.status not in {
                InterruptStatus.REQUESTED,
                InterruptStatus.WAITING_USER,
            }:
                return
            if pending.status is InterruptStatus.REQUESTED:
                pending = pending_repo.mark_waiting(pending.id)
            events = EventRepository(session).list_since(task_id, 0)
            already_visible = any(
                event.node == pending.node
                and event.status is NodeStatus.WAITING_USER
                for event in events
            )
        if already_visible:
            return
        await self._publish_node(
            task_id,
            pending.node,
            NodeStatus.WAITING_USER,
            input_summary=pending.reason,
            next_action=pending.required_action,
            logs=["waiting interrupt restored during startup reconciliation"],
        )

    async def _recover_approved_step(self, task_id: str) -> bool:
        """Resume an approved step after a crash without losing the approval.

        If the checkpoint has already advanced past the interrupted node, the
        resume command was durably accepted before the crash and normal graph
        continuation is sufficient.
        """
        with Session(get_engine()) as session:
            pending = PendingInterruptRepository(session).get_active(task_id)
        if (
            pending is None
            or pending.kind is not InterruptKind.STEP_APPROVAL
            or pending.status is not InterruptStatus.RESUME_PENDING
        ):
            return False

        decision = await self._match_checkpoint_approval(task_id)
        if decision == "resume":
            return self._schedule_run(task_id, resume=True)
        if decision == "continue":
            return self._schedule_run(task_id, resume=False)
        return False

    async def _match_checkpoint_approval(self, task_id: str) -> str:
        """Compare the stored approval with the checkpoint before any resume command.

        The database session is closed before the checkpoint read. Returns
        ``resume``, ``continue``, ``wait``, or ``stop``.
        """
        with Session(get_engine()) as session:
            pending = PendingInterruptRepository(session).get_active(task_id)
        if (
            pending is None
            or pending.kind is not InterruptKind.STEP_APPROVAL
            or pending.status is not InterruptStatus.RESUME_PENDING
        ):
            return "stop"
        try:
            graph = await ensure_execute_graph()
            snapshot = await graph.aget_state(self._graph_config(task_id))
        except Exception:
            await self._publish_manual_interrupt_review(task_id, pending.node)
            return "stop"
        status, identity = self._classify_step_interrupt(
            task_id, pending.node, snapshot
        )
        if status == "unknown":
            await self._publish_manual_interrupt_review(task_id, pending.node)
            return "stop"
        if status == "known" and identity != pending.idempotency_key:
            fields = _whitelist_interrupt(snapshot, pending.node)
            scope = capture_step_scope(_interrupt_payload(snapshot))
            kind = interrupt_kind_from_payload(_interrupt_payload(snapshot))
            with Session(get_engine()) as session:
                PendingInterruptRepository(session).handoff_resumed(
                    old_id=pending.id,
                    task_id=task_id,
                    node=pending.node,
                    kind=kind,
                    reason=fields["reason"],
                    required_action=fields["required_action"],
                    risk=fields["risk"],
                    idempotency_key=identity or "",
                    approval_scope=scope.model_dump(mode="json") if scope else None,
                )
            await self._publish_node(
                task_id,
                pending.node,
                NodeStatus.WAITING_USER,
                input_summary=fields["reason"],
                next_action=fields["required_action"],
                logs=["checkpoint interrupt replaced the previous approval"],
            )
            return "wait"
        if pending.node not in tuple(getattr(snapshot, "next", None) or ()):
            with Session(get_engine()) as session:
                PendingInterruptRepository(session).resolve(
                    task_id,
                    pending.idempotency_key,
                )
            return "continue"
        return "resume"

    async def _publish_manual_interrupt_review(self, task_id: str, node: str) -> None:
        await self._publish_node(
            task_id,
            node,
            NodeStatus.WAITING_USER,
            input_summary="审批身份无法确认",
            next_action="请人工核对此任务的审批后再继续",
            logs=["automatic resume stopped because the interrupt identity is unknown"],
        )

    async def pause_for_replan(
        self,
        task_id: str,
        reason: str,
        *,
        timeout_seconds: float = 30.0,
    ):
        with Session(get_engine()) as session:
            task = TaskRepository(session).get(task_id)
            if task is None:
                raise TaskNotFoundError(task_id)
            if task.status is not TaskStatus.EXECUTING:
                raise InvalidTransitionError(
                    f"cannot pause execution from status {task.status.value}"
                )
            repo = PendingInterruptRepository(session)
            active = repo.get_active(task_id)
            if active is None:
                pending = repo.request(
                    task_id=task_id,
                    node="replan_gate",
                    kind=InterruptKind.REPLAN,
                    reason=reason or "execution replan requested",
                    required_action="review and approve the regenerated plan",
                    risk="medium",
                    idempotency_key=f"{task_id}:replan:{uuid.uuid4().hex}",
                )
            elif active.kind is InterruptKind.REPLAN:
                pending = active
            else:
                raise ExecutionConflictError(
                    f"task {task_id} has a workflow step awaiting approval"
                )

        pause_event = self._pause_events.setdefault(task_id, asyncio.Event())
        current_run = self._background_tasks.get(task_id)
        if current_run is None or current_run.done():
            graph = await ensure_execute_graph()
            snapshot = await graph.aget_state(self._graph_config(task_id))
            if not snapshot.values:
                raise ExecutionConflictError(
                    f"task {task_id} has no durable execution checkpoint"
                )
            await self._mark_replan_waiting(task_id)

        try:
            await asyncio.wait_for(pause_event.wait(), timeout=timeout_seconds)
        except TimeoutError as exc:
            raise ExecutionConflictError(
                f"timed out while pausing task {task_id} at a node boundary"
            ) from exc

        if current_run is not None and not current_run.done():
            with contextlib.suppress(Exception):
                await current_run
        with Session(get_engine()) as session:
            active = PendingInterruptRepository(session).get_active(task_id)
        if active is None or active.kind is not InterruptKind.REPLAN:
            raise ExecutionConflictError(
                f"task {task_id} lost its durable replan interrupt"
            )
        return active

    async def resume_after_replan(self, task_id: str) -> None:
        with Session(get_engine()) as session:
            repo = PendingInterruptRepository(session)
            pending = repo.get_active(task_id)
            if (
                pending is None
                or pending.kind is not InterruptKind.REPLAN
                or pending.status is not InterruptStatus.RESUME_PENDING
            ):
                raise ExecutionConflictError(
                    f"task {task_id} has no approved replan awaiting resume"
                )
            if claimed_start_intent(session, task_id, pending.id) is None:
                raise ExecutionConflictError(
                    f"task {task_id} has no explicit execute intent"
                )
            from ..storage.repositories import PlanRepository

            if PlanRepository(session).get_latest_by_task(task_id) is None:
                return
            state = self._build_initial_state(session, task_id)

        graph = await ensure_execute_graph()
        config = self._graph_config(task_id)
        snapshot = await graph.aget_state(config)
        if not snapshot.values:
            raise ExecutionConflictError(
                f"task {task_id} has no durable execution checkpoint"
            )
        refreshed = {
            "goal": state.get("goal"),
            "repo_urls": list(state.get("repo_urls") or []),
            "paper_urls": list(state.get("paper_urls") or []),
            "output_language": state.get("output_language"),
            "template": state.get("template"),
            "permissions": state.get("permissions") or {},
            "disabled_node_ids": state.get("disabled_node_ids", []),
        }
        previous_scope = (
            snapshot.values.get("goal"),
            list(snapshot.values.get("repo_urls") or []),
            list(snapshot.values.get("paper_urls") or []),
            snapshot.values.get("template"),
        )
        next_scope = (
            refreshed["goal"],
            refreshed["repo_urls"],
            refreshed["paper_urls"],
            refreshed["template"],
        )
        if previous_scope != next_scope or pending.reason in {SCOPE_CHANGED_REASON, STEP_REJECTED_REPLAN_REASON}:
            await GraphController(graph, config).restart_from_start(refreshed)
        else:
            update = {"disabled_node_ids": state.get("disabled_node_ids", [])}
            await GraphController(graph, config).patch_preserving_route(update)

        self._pause_events.pop(task_id, None)
        current_run = self._background_tasks.get(task_id)
        if current_run is not None and not current_run.done():
            with contextlib.suppress(Exception):
                await current_run
        if not self._acquire_run_lease(task_id):
            raise ExecutionConflictError(
                f"task {task_id} is already being resumed by another runner"
            )
        self._launch_owned_run(task_id)

    def _build_execute_context(self, task_id: str, session: Session) -> ExecuteContext:
        settings = get_settings()
        chroma_base = settings.chroma_index_dir
        model_gateway = get_model_gateway()

        from ..storage.repositories import PlanRepository

        plan_row = PlanRepository(session).get_latest_row(task_id)
        plan_version = None if plan_row is None else int(plan_row.version)

        def _vector_factory(tid: str) -> TaskVectorStore:
            return TaskVectorStore(
                tid, persist_dir=chroma_base, plan_version=plan_version
            )

        return ExecuteContext(
            task_id=task_id,
            event_bus=self.event_bus,
            evidence_service=EvidenceService(session),
            repo_adapter=GitingestAdapter(),
            paper_adapter=PaperQAAdapter(model_gateway=model_gateway),
            web_adapter=GPTResearcherAdapter(),
            model_gateway=model_gateway,
            vector_store_factory=_vector_factory,
            sandbox_runner=SandboxRunner(settings),
            allow_legacy_reader_fallback=bool(
                getattr(model_gateway, "allow_legacy_reader_fallback", False)
            ),
            owner_id=self._owner_id,
            plan_version=plan_version,
        )

    @staticmethod
    def _build_initial_state(session: Session, task_id: str) -> MOState:
        task = TaskRepository(session).get(task_id)
        if task is None:
            raise TaskNotFoundError(task_id)
        permissions = task.permissions.model_dump()

        # F-004: 从最新已批准计划中读取用户禁用的步骤
        from ..storage.repositories import PlanRepository
        from ..models.enums import PlanStepStatus

        disabled_node_ids: list[str] = []
        latest_plan = PlanRepository(session).get_latest_by_task(task_id)
        if latest_plan:
            for step in latest_plan.proposed_steps:
                if (
                    step.status is PlanStepStatus.SKIPPED
                    and step.node_id != "report_writer"
                ):
                    disabled_node_ids.append(step.node_id)

        research_mode = getattr(task, "research_mode", "repo") or "repo"
        if research_mode == "paper_only":
            for node_id in ("repo_ingest", "code_understanding", "reproducibility", "sandbox_runner", "comparison_builder"):
                if node_id not in disabled_node_ids:
                    disabled_node_ids.append(node_id)
        research_directives = dict(latest_plan.research_directives) if latest_plan else {}
        research_directives.setdefault("research_mode", research_mode)

        return {
            "task_id": task_id,
            "goal": task.goal,
            "repo_urls": list(task.repo_urls),
            "paper_urls": list(task.paper_urls),
            "output_language": task.output_language.value,
            "template": task.template,
            "permissions": permissions,
            "disabled_node_ids": disabled_node_ids,
            "research_mode": research_mode,
            "research_contract": dict(getattr(task, "research_contract", None) or {}),
            "research_directives": research_directives,
            "plan_assumptions": list(latest_plan.assumptions) if latest_plan else [],
            "repo_cards": [],
            "evidence_items": [],
            "ingested_repos": [],
            "code_insights": [],
            "comparison": None,
            "paper_materials": [],
            "reproducibility": None,
            "errors": [],
        }

    def _graph_config(self, task_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": f"exec:{task_id}"}}

    async def _publish_node(
        self,
        task_id: str,
        node: str,
        status: NodeStatus,
        *,
        input_summary: str | None = None,
        output_summary: str | None = None,
        logs: list[str] | None = None,
        error_message: str | None = None,
        next_action: str | None = None,
        evidence_ids: list[str] | None = None,
    ) -> NodeEvent:
        from datetime import datetime, timezone

        event = NodeEvent(
            task_id=task_id,
            seq=0,
            node=node,
            status=status,
            input_summary=input_summary,
            output_summary=output_summary,
            evidence_ids=evidence_ids or [],
            logs=logs or [],
            error_message=error_message,
            next_action=next_action,
            created_at=datetime.now(timezone.utc),
        )
        return await self.event_bus.publish(event)

    @staticmethod
    def _checkpoint_id(snapshot: Any) -> str:
        config = getattr(snapshot, "config", None) or {}
        configurable = config.get("configurable") or {}
        return str(configurable.get("checkpoint_id") or "current")

    def _classify_step_interrupt(
        self,
        task_id: str,
        node: str,
        snapshot: Any,
    ) -> tuple[str, str | None]:
        values: list[Any] = []
        for paused in getattr(snapshot, "tasks", None) or ():
            for item in getattr(paused, "interrupts", None) or ():
                values.append(getattr(item, "value", None))
        if not values:
            return "absent", None
        if not any(isinstance(value, dict) for value in values):
            return "unknown", None
        payload = _interrupt_payload(snapshot)
        kind = interrupt_kind_from_payload(payload)
        identity = f"{task_id}:{node}:{self._checkpoint_id(snapshot)}:{kind.value}"
        repo_url = payload.get("repo")
        if isinstance(repo_url, str) and repo_url:
            identity = f"{identity}:{repo_url}"
        return "known", identity

    def _step_interrupt_identity(
        self,
        task_id: str,
        node: str,
        snapshot: Any,
    ) -> str | None:
        status, identity = self._classify_step_interrupt(task_id, node, snapshot)
        if status == "known":
            return identity
        return None

    def _persist_step_interrupt(
        self,
        task_id: str,
        node: str,
        snapshot: Any,
    ) -> None:
        identity = self._step_interrupt_identity(task_id, node, snapshot)
        if identity is None:
            raise ExecutionConflictError(
                f"task {task_id} checkpoint has no interrupt identity"
            )
        payload = _interrupt_payload(snapshot)
        payload_id = payload.get("interrupt_id")
        fields = _whitelist_interrupt(snapshot, node)
        kind = interrupt_kind_from_payload(payload)
        scope = capture_step_scope(payload) if kind is InterruptKind.STEP_APPROVAL else None
        with Session(get_engine()) as session:
            repo = PendingInterruptRepository(session)
            active = repo.get_active(task_id)
            if (
                isinstance(payload_id, str)
                and active is not None
                and active.id == payload_id
            ):
                pending = active
            elif active is None:
                pending = repo.request(
                    task_id=task_id,
                    node=node,
                    kind=kind,
                    reason=fields["reason"],
                    required_action=fields["required_action"],
                    risk=fields["risk"],
                    idempotency_key=identity,
                    approval_scope=scope.model_dump(mode="json") if scope else None,
                    status=InterruptStatus.WAITING_USER,
                )
            elif active.idempotency_key == identity:
                pending = active
            elif active.status is InterruptStatus.RESUME_PENDING:
                pending = repo.handoff_resumed(
                    old_id=active.id,
                    task_id=task_id,
                    node=node,
                    kind=kind,
                    reason=fields["reason"],
                    required_action=fields["required_action"],
                    risk=fields["risk"],
                    idempotency_key=identity,
                    approval_scope=scope.model_dump(mode="json") if scope else None,
                )
            else:
                raise PendingInterruptConflict(
                    f"task {task_id} already has a different active interrupt"
                )
            if pending.status is not InterruptStatus.WAITING_USER:
                repo.mark_waiting(pending.id)
        self._pending_interrupt[task_id] = node

    async def _mark_replan_waiting(self, task_id: str) -> None:
        should_publish = False
        reason = "execution replan requested"
        with Session(get_engine()) as session:
            repo = PendingInterruptRepository(session)
            pending = repo.get_active(task_id)
            if pending is None or pending.kind is not InterruptKind.REPLAN:
                raise ExecutionConflictError(
                    f"task {task_id} has no active replan request"
                )
            reason = pending.reason
            if pending.status is InterruptStatus.REQUESTED:
                repo.mark_waiting(pending.id)
                should_publish = True
        if should_publish:
            await self._publish_node(
                task_id,
                "replan_gate",
                NodeStatus.WAITING_USER,
                input_summary=reason,
                next_action="审阅并批准重新生成的计划",
                logs=["execution paused at a durable node boundary for replan"],
            )
        self._pause_events.setdefault(task_id, asyncio.Event()).set()

    async def _pause_if_replan_requested(self, task_id: str) -> bool:
        with Session(get_engine()) as session:
            pending = PendingInterruptRepository(session).get_active(task_id)
        if pending is None or pending.kind is not InterruptKind.REPLAN:
            return False
        if pending.status in {
            InterruptStatus.REQUESTED,
            InterruptStatus.WAITING_USER,
        }:
            await self._mark_replan_waiting(task_id)
            return True
        return False

    def _resolve_resumed_step(self, task_id: str, node: str) -> None:
        """Resolve approval only after LangGraph durably emits the resumed node."""
        with Session(get_engine()) as session:
            repo = PendingInterruptRepository(session)
            pending = repo.get_active(task_id)
            if (
                pending is not None
                and pending.kind is InterruptKind.STEP_APPROVAL
                and pending.status is InterruptStatus.RESUME_PENDING
                and pending.node == node
            ):
                repo.resolve(task_id, pending.idempotency_key)

    async def _fail_task(self, task_id: str, node: str, message: str) -> None:
        await self._publish_node(
            task_id,
            node,
            NodeStatus.FAILED,
            error_message=message,
            logs=[f"node {node} failed: {message[:200]}"],
        )
        with Session(get_engine()) as session:
            task_repo = TaskRepository(session)
            task = task_repo.get(task_id)
            if task and task.status is not TaskStatus.FAILED:
                task_repo.update_status(task_id, TaskStatus.FAILED)

    def _resolve_finished_control_interrupt(self, task_id: str) -> None:
        with Session(get_engine()) as session:
            repository = PendingInterruptRepository(session)
            pending = repository.get_active(task_id)
            if (
                pending is not None
                and pending.kind in {InterruptKind.REPLAN, InterruptKind.REPORT_RECOVERY}
                and pending.status is InterruptStatus.RESUME_PENDING
            ):
                repository.resolve(task_id, pending.idempotency_key)

    async def _close_orphaned_report_operation(
        self, task_id: str, operation_key: str | None, exc: BaseException
    ) -> bool:
        """Close a report attempt whose generator crashed while it was still running."""
        if not operation_key:
            return False
        from .report_operation_close import close_report_operations

        for attempt in range(3):
            try:
                with Session(get_engine()) as session:
                    close_report_operations(
                        session,
                        operation_key=operation_key,
                        status="needs_review",
                        error_summary=f"{type(exc).__name__}: {str(exc)[:200]}",
                        task_id=task_id,
                    )
                return True
            except Exception:
                logger.warning(
                    "orphaned report operation close failed for task %s (attempt %d)",
                    task_id, attempt + 1, exc_info=True,
                )
                await asyncio.sleep(2 * (attempt + 1))
        return False

    async def _report_writer_outcome(self, task_id: str):
        from .report_operation_close import report_writer_durable_outcome

        with Session(get_engine()) as session:
            return report_writer_durable_outcome(session, task_id)

    @staticmethod
    def _report_writer_event_matches(event: NodeEvent, outcome: Any) -> bool:
        if event.status.value != outcome.status:
            return False
        if outcome.status == "waiting_user":
            return (
                bool(event.input_summary)
                and bool(event.next_action)
                and event.input_summary == outcome.input_summary
                and event.next_action == outcome.next_action
            )
        if outcome.status == "completed":
            return bool(event.output_summary) and event.output_summary == outcome.output_summary
        return False

    async def _publish_durable_report_writer(self, task_id: str) -> bool:
        """Publish report_writer from the durable result. An empty update is not enough."""
        outcome = await self._report_writer_outcome(task_id)
        if outcome is None or outcome.status == "in_progress":
            return False
        with Session(get_engine()) as session:
            events = EventRepository(session).list_since(task_id, 0)
        last = None
        for event in events:
            if event.node == "report_writer":
                last = event
        if last is not None and self._report_writer_event_matches(last, outcome):
            return True
        if outcome.status == "completed":
            await self._publish_node(
                task_id,
                "report_writer",
                NodeStatus.COMPLETED,
                output_summary=outcome.output_summary,
            )
            return True
        await self._publish_node(
            task_id,
            "report_writer",
            NodeStatus.WAITING_USER,
            input_summary=outcome.input_summary,
            next_action=outcome.next_action,
        )
        return True

    async def _complete_task(self, task_id: str) -> None:
        self._resolve_finished_control_interrupt(task_id)
        with Session(get_engine()) as session:
            task_repo = TaskRepository(session)
            task = task_repo.get(task_id)
            if task and task.status is TaskStatus.EXECUTING:
                legacy_report = ReportRepository(session).get_by_task(task_id)
                v3_snapshot = ReportSnapshotRepository(session).get_latest(task_id)
                if legacy_report is None and v3_snapshot is None:
                    raise ExecutionConflictError(
                        f"task {task_id} completed without a persisted report"
                    )
                ensure_transition(task.status, TaskStatus.REPORT_DRAFT)
                task_repo.update_status(task_id, TaskStatus.REPORT_DRAFT)

    async def _stream_graph(
        self,
        task_id: str,
        graph: Any,
        input_state: Any,
        config: dict[str, Any],
    ) -> None:
        """用 astream 驱动 Execute 图，集中管理节点生命周期事件。

        - 节点启动前发 PENDING（执行层负责）
        - 节点产出后发 COMPLETED（执行层负责）
        - 节点内部发 RUNNING（节点自己负责细粒度进度）
        - GraphInterrupt → WAITING_USER
        - 其它异常 → FAILED（兜底保证）
        """
        snapshot = await graph.aget_state(config)
        is_resume = bool(snapshot.values) and bool(snapshot.next)
        last_node = snapshot.next[0] if snapshot.next else "execute_graph"

        # ---- 发布初始节点状态 ----
        if is_resume:
            for node in snapshot.next:
                await self._publish_node(
                    task_id,
                    node,
                    NodeStatus.RUNNING,
                    input_summary="继续执行",
                )
        elif snapshot.next:
            for node in snapshot.next:
                await self._publish_node(
                    task_id,
                    node,
                    NodeStatus.PENDING,
                    input_summary="准备执行",
                )
        else:
            # 全新执行——首节点固定为 repo_ingest
            await self._publish_node(
                task_id,
                "repo_ingest",
                NodeStatus.PENDING,
                input_summary="准备执行",
            )

        # ---- astream 驱动图执行 ----
        try:
            async for chunk in graph.astream(
                input_state, config, stream_mode="updates"
            ):
                # 检测 interrupt（stream_mode="updates" 以 chunk 形式返回）
                if "__interrupt__" in chunk:
                    try:
                        snapshot = await graph.aget_state(config)
                    except Exception:
                        logger.exception(
                            "checkpoint read failed while pausing task %s",
                            task_id,
                        )
                        await self._fail_task(
                            task_id,
                            last_node,
                            "workflow paused but the checkpoint could not be read",
                        )
                        return
                    if snapshot.next:
                        node = snapshot.next[0]
                        self._persist_step_interrupt(task_id, node, snapshot)
                        if node == "report_writer":
                            published = await self._publish_durable_report_writer(task_id)
                            if not published:
                                payload = _interrupt_payload(snapshot)
                                await self._publish_node(
                                    task_id,
                                    node,
                                    NodeStatus.WAITING_USER,
                                    input_summary=_safe_interrupt_text(
                                        payload.get("reason"),
                                        "等待用户审批",
                                    ),
                                    next_action=_safe_interrupt_text(
                                        payload.get("required_action"),
                                        "请审批以继续执行",
                                    ),
                                )
                        else:
                            await self._publish_node(
                                task_id,
                                node,
                                NodeStatus.WAITING_USER,
                                input_summary="等待用户审批",
                                next_action="请审批以继续执行",
                            )
                    return

                node_names = [name for name in chunk if name != "__interrupt__"]
                if node_names:
                    last_node = node_names[-1]
                try:
                    snapshot = await graph.aget_state(config)
                except Exception as state_exc:
                    logger.exception(
                        "checkpoint read failed after %s for task %s",
                        last_node,
                        task_id,
                    )
                    await self._fail_task(task_id, last_node, str(state_exc)[:500])
                    return
                next_nodes = set(snapshot.next or ())

                for node_name, node_update in chunk.items():
                    self._resolve_resumed_step(task_id, node_name)
                    if node_name == "report_writer":
                        await self._publish_durable_report_writer(task_id)
                        continue
                    # 自跳转仍在 next 中时保持进行中，不把该节点发布成已完成。
                    output_summary = None
                    evidence_ids: list[str] = []
                    if isinstance(node_update, dict):
                        repo_cards = node_update.get("repo_cards") or []
                        if repo_cards:
                            output_summary = (
                                f"已摄取 {len(repo_cards)} 个仓库"
                            )
                        evidence_ids = (
                            node_update.get("evidence_ids") or evidence_ids
                        )

                    await self._publish_node(
                        task_id,
                        node_name,
                        NodeStatus.RUNNING if node_name in next_nodes else NodeStatus.COMPLETED,
                        output_summary=output_summary,
                        evidence_ids=evidence_ids,
                    )

                if await self._pause_if_replan_requested(task_id):
                    return

                for node in snapshot.next or ():
                    if node not in chunk:
                        await self._publish_node(
                            task_id,
                            node,
                            NodeStatus.PENDING,
                            input_summary="准备执行",
                        )

            # 图正常结束。report_writer 只认已提交的快照和恢复中断。
            outcome = await self._report_writer_outcome(task_id)
            if outcome is not None and outcome.status == "waiting_user":
                await self._publish_durable_report_writer(task_id)
                return
            if outcome is not None and outcome.status == "in_progress":
                return
            if outcome is not None and outcome.status == "completed":
                await self._publish_durable_report_writer(task_id)
            await self._complete_task(task_id)

        except RecoveryWindowHalt:
            raise
        except GraphInterrupt:
            # ainvoke 模式下的中断（兼容旧调用路径）
            try:
                snapshot = await graph.aget_state(config)
            except Exception:
                logger.exception(
                    "checkpoint read failed while handling interrupt for task %s",
                    task_id,
                )
                await self._fail_task(
                    task_id,
                    last_node,
                    "workflow interrupted but the checkpoint could not be read",
                )
                return
            if snapshot.next:
                node = snapshot.next[0]
                self._persist_step_interrupt(task_id, node, snapshot)
                if node == "report_writer":
                    published = await self._publish_durable_report_writer(task_id)
                    if not published:
                        payload = _interrupt_payload(snapshot)
                        await self._publish_node(
                            task_id,
                            node,
                            NodeStatus.WAITING_USER,
                            input_summary=_safe_interrupt_text(
                                payload.get("reason"),
                                "等待用户审批",
                            ),
                            next_action=_safe_interrupt_text(
                                payload.get("required_action"),
                                "请审批以继续执行",
                            ),
                        )
                else:
                    await self._publish_node(
                        task_id,
                        node,
                        NodeStatus.WAITING_USER,
                        input_summary="等待用户审批",
                        next_action="请审批以继续执行",
                    )

        except Exception as exc:
            # 兜底：节点异常 → 统一通过 _fail_task 发布 FAILED（F-010: 不重复发布）
            failed_node = last_node
            try:
                snapshot = await graph.aget_state(config)
                if snapshot.next:
                    failed_node = snapshot.next[0]
            except Exception:
                logger.exception(
                    "checkpoint read failed while handling %s for task %s",
                    failed_node,
                    task_id,
                )
            if failed_node == "report_writer":
                outcome = await self._report_writer_outcome(task_id)
                if outcome is not None and outcome.status == "in_progress":
                    # The generator died before it could close its operation (e.g. its
                    # own close hit "database is locked"). Nobody else owns this run:
                    # returning here left the task EXECUTING with no lease until the
                    # next restart. Close the attempt and fail the task instead.
                    await self._close_orphaned_report_operation(
                        task_id, outcome.operation_key, exc
                    )
                elif outcome is not None and outcome.status != "completed":
                    if outcome.status == "waiting_user":
                        await self._publish_durable_report_writer(task_id)
                    return
            if isinstance(exc, StepApprovalChanged):
                # The old decision must not block the legitimate replan/approve/
                # explicit-execute flow or be replayed by startup recovery.
                with Session(get_engine()) as session:
                    repo = PendingInterruptRepository(session)
                    pending = repo.get_active(task_id)
                    if pending is not None and pending.kind is InterruptKind.STEP_APPROVAL and pending.status is InterruptStatus.RESUME_PENDING:
                        repo.handoff_resumed(
                            old_id=pending.id, task_id=task_id, node=failed_node,
                            kind=InterruptKind.REPLAN, reason=SCOPE_CHANGED_REASON,
                            required_action="重新规划并批准新计划，再明确开始执行；新对象仍需单独审批",
                            risk="high", idempotency_key=f"{pending.id}:scope-changed:replan",
                        )
            await self._fail_task(task_id, failed_node, str(exc)[:500])

    async def _run(self, task_id: str) -> None:
        try:
            graph = await ensure_execute_graph()
            config = self._graph_config(task_id)
            try:
                snapshot = await graph.aget_state(config)
            except Exception:
                self._unrecoverable_checkpoints.append(task_id)
                return
            async with self._registered_context(task_id) as session:
                if not snapshot.values:
                    state = self._build_initial_state(session, task_id)
                else:
                    state = None
                await self._stream_graph(task_id, graph, state, config)
        except RecoveryWindowHalt:
            raise
        except Exception as exc:
            logger.exception("_run failed for task %s", task_id)
            await self._fail_task(task_id, "execute_graph", str(exc)[:500])

    async def _resume(self, task_id: str) -> None:
        decision = await self._match_checkpoint_approval(task_id)
        if decision != "resume":
            return
        try:
            graph = await ensure_execute_graph()
            config = self._graph_config(task_id)
            with Session(get_engine()) as session:
                pending = PendingInterruptRepository(session).get_active(task_id)
                scope = public_step_scope(pending.approval_scope) if pending else None
            async with self._registered_context(task_id):
                await self._stream_graph(
                    task_id,
                    graph,
                    Command(resume={"approved": True, "approval_fingerprint": scope.fingerprint if scope else None}),
                    config,
                )
        except RecoveryWindowHalt:
            raise
        except Exception as exc:
            logger.exception("_resume failed for task %s", task_id)
            await self._fail_task(task_id, "execute_graph", str(exc)[:500])


@lru_cache
def get_execution_service() -> ExecutionService:
    return ExecutionService(get_event_bus())


def reset_execution_service_cache() -> None:
    if hasattr(get_execution_service, "cache_clear"):
        get_execution_service.cache_clear()
