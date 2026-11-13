"""数据访问层（Repository）。

负责 TaskTable（DB 行）与 TaskResponse（API 模型）之间的映射。
上层 service 不直接接触 SQLModel 会话之外的 ORM 细节。
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, case, exists, func, or_, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session, select

from ..models.enums import OutputLanguage, TaskStatus
from ..models.execution_control import (
    ExecutionLease,
    InterruptKind,
    InterruptStatus,
    PendingInterrupt,
)
from ..models.evidence import EvidenceItem
from ..models.events import NodeEvent
from ..models.plan import Plan
from ..models.comparison import ComparisonMatrix
from ..models.reproducibility import ReproducibilityReport
from ..models.report import Report
from ..models.report_operation import (
    OperationCloseRejected,
    ReportGenerationOperation,
    ReportGenerationStatus,
)
from ..models.report_seed import ReportSectionSeed
from ..models.repo import RepoCard
from ..models.task import TaskPermissions, TaskResponse
from .repo_ingest_tables import RepoIngestRecordTable
from .tables import (
    ComparisonTable,
    EvidenceTable,
    ExecutionLeaseTable,
    PendingInterruptTable,
    ReproducibilityTable,
    NodeEventTable,
    PlanTable,
    RepoCardTable,
    ReportGenerationOperationTable,
    ReportFeedbackTable,
    ReportGenerationStageTable,
    ReportQualityEvaluationTable,
    ReportSectionSeedTable,
    ReportSnapshotTable,
    ReportTable,
    ResearchArtifactTable,
    ResearchGenerationOperationTable,
    TaskTable,
)


def _to_response(
    row: TaskTable, *, updated_at: datetime | None = None
) -> TaskResponse:
    return TaskResponse(
        task_id=row.id,
        goal=row.goal,
        status=TaskStatus(row.status),
        repo_urls=list(row.repo_urls or []),
        paper_urls=list(row.paper_urls or []),
        output_language=OutputLanguage(row.output_language),
        template=row.template,
        permissions=TaskPermissions(**(row.permissions or {})),
        research_mode=row.research_mode or "repo",
        proposal_id=row.proposal_id,
        contract_version=row.contract_version,
        research_contract=dict(row.research_contract or {}),
        created_at=row.created_at,
        updated_at=updated_at or row.created_at,
    )


class TaskRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, row: TaskTable) -> TaskResponse:
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _to_response(row)

    @staticmethod
    def _activity_projection():
        latest_event_at = func.max(NodeEventTable.created_at)
        updated_at = case(
            (
                latest_event_at.is_not(None)
                & (latest_event_at > TaskTable.created_at),
                latest_event_at,
            ),
            else_=TaskTable.created_at,
        ).label("updated_at")
        return (
            select(TaskTable, updated_at)
            .outerjoin(NodeEventTable, NodeEventTable.task_id == TaskTable.id)
            .group_by(TaskTable.id)
        ), updated_at

    def _get_with_activity(self, task_id: str) -> TaskResponse | None:
        statement, _updated_at = self._activity_projection()
        result = self.session.exec(
            statement.where(TaskTable.id == task_id)
        ).first()
        if result is None:
            return None
        row, updated_at = result
        return _to_response(row, updated_at=updated_at)

    def list(self) -> list[TaskResponse]:
        statement, updated_at = self._activity_projection()
        rows = self.session.exec(statement.order_by(updated_at.desc())).all()
        return [_to_response(row, updated_at=activity) for row, activity in rows]

    def page(self, *, limit: int, offset: int) -> list[TaskResponse]:
        statement, updated_at = self._activity_projection()
        rows = self.session.exec(
            statement.order_by(updated_at.desc()).offset(offset).limit(limit)
        ).all()
        return [_to_response(row, updated_at=activity) for row, activity in rows]

    def count(self) -> int:
        rows = self.session.exec(select(TaskTable.id)).all()
        return len(rows)

    def list_by_statuses(
        self, statuses: set[TaskStatus]
    ) -> list[TaskResponse]:
        if not statuses:
            return []
        statement, _updated_at = self._activity_projection()
        rows = self.session.exec(
            statement
            .where(TaskTable.status.in_([status.value for status in statuses]))
            .order_by(TaskTable.created_at.asc())
        ).all()
        return [_to_response(row, updated_at=activity) for row, activity in rows]

    def get(self, task_id: str) -> TaskResponse | None:
        return self._get_with_activity(task_id)

    def update_status(self, task_id: str, status: TaskStatus) -> TaskResponse | None:
        row = self.session.get(TaskTable, task_id)
        if row is None:
            return None
        row.status = status.value
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _to_response(row)

    def update_repo_urls(
        self, task_id: str, repo_urls: list[str]
    ) -> TaskResponse | None:
        """更新任务的仓库列表（F-015：用户在候选清单中选定后写回）。"""
        row = self.session.get(TaskTable, task_id)
        if row is None:
            return None
        row.repo_urls = list(repo_urls)
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _to_response(row)

    def delete_bundle(self, task_id: str) -> list[str] | None:
        """硬删除任务及所有主业务库关联记录，返回需清理的 PlanMode thread_id。

        当前表未启用外键级联，所以这里显式按 task_id 清理关联表，并只提交一次。
        """
        task = self.session.get(TaskTable, task_id)
        if task is None:
            return None

        plan_rows = self.session.exec(
            select(PlanTable).where(PlanTable.task_id == task_id)
        ).all()
        plan_thread_ids = [row.thread_id for row in plan_rows]

        table_types = (
            PendingInterruptTable,
            ExecutionLeaseTable,
            NodeEventTable,
            ResearchGenerationOperationTable,
            ReportGenerationStageTable,
            ReportFeedbackTable,
            ReportQualityEvaluationTable,
            ReportSnapshotTable,
            ResearchArtifactTable,
            ReportTable,
            ReportGenerationOperationTable,
            ReportSectionSeedTable,
            ComparisonTable,
            ReproducibilityTable,
            RepoCardTable,
            RepoIngestRecordTable,
            EvidenceTable,
            PlanTable,
        )
        try:
            for table_type in table_types:
                rows = self.session.exec(
                    select(table_type).where(table_type.task_id == task_id)
                ).all()
                for row in rows:
                    self.session.delete(row)
            self.session.delete(task)
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

        return plan_thread_ids


class PlanRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def count_by_task(self, task_id: str) -> int:
        rows = self.session.exec(
            select(PlanTable).where(PlanTable.task_id == task_id)
        ).all()
        return len(rows)

    def create(
        self,
        *,
        plan: Plan,
        version: int,
        thread_id: str,
        approved: bool = False,
    ) -> Plan:
        row = PlanTable(
            id=plan.id,
            task_id=plan.task_id,
            version=version,
            thread_id=thread_id,
            plan_data=plan.model_dump(mode="json"),
            approved=approved,
            created_at=plan.created_at,
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return Plan.model_validate(row.plan_data)

    def get_latest_by_task(self, task_id: str) -> Plan | None:
        row = self.session.exec(
            select(PlanTable)
            .where(PlanTable.task_id == task_id)
            .order_by(PlanTable.version.desc())
        ).first()
        if row is None:
            return None
        return Plan.model_validate(row.plan_data)

    def get_latest_row(self, task_id: str) -> PlanTable | None:
        return self.session.exec(
            select(PlanTable)
            .where(PlanTable.task_id == task_id)
            .order_by(PlanTable.version.desc())
        ).first()

    def approve_if_latest(self, plan: Plan) -> bool:
        """Claim the reviewed plan and task in one write transaction; caller commits.

        The conditional write acquires SQLite's writer lock before changing the
        plan, so a concurrent replacement cannot pass between check and write.
        """
        latest_id = (
            select(PlanTable.id).where(PlanTable.task_id == plan.task_id)
            .order_by(PlanTable.version.desc()).limit(1).scalar_subquery()
        )
        claimed = self.session.execute(
            update(TaskTable).where(
                TaskTable.id == plan.task_id,
                TaskTable.status == TaskStatus.WAITING_USER_APPROVAL.value,
                latest_id == plan.id,
            ).values(status=TaskStatus.PLAN_APPROVED.value)
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            return False
        self.session.execute(
            update(PlanTable).where(PlanTable.id == plan.id)
            .values(plan_data=plan.model_dump(mode="json"), approved=True)
            .execution_options(synchronize_session=False)
        )
        return True

    def update_plan_data(self, plan_id: str, plan_data: dict, *, approved: bool) -> Plan | None:
        row = self.session.get(PlanTable, plan_id)
        if row is None:
            return None
        row.plan_data = plan_data
        row.approved = approved
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return Plan.model_validate(row.plan_data)


def _event_to_row(event: NodeEvent) -> NodeEventTable:
    return NodeEventTable(
        id=uuid.uuid4().hex,
        task_id=event.task_id,
        seq=event.seq,
        node=event.node,
        status=event.status.value,
        payload=event.model_dump(mode="json"),
        created_at=event.created_at,
    )


def _row_to_event(row: NodeEventTable) -> NodeEvent:
    data = dict(row.payload or {})
    data.setdefault("task_id", row.task_id)
    data.setdefault("seq", row.seq)
    data.setdefault("node", row.node)
    data.setdefault("status", row.status)
    data.setdefault("created_at", row.created_at)
    return NodeEvent.model_validate(data)


class EventRepository:
    _append_lock = threading.Lock()

    def __init__(self, session: Session) -> None:
        self.session = session

    def max_seq(self, task_id: str) -> int:
        rows = self.session.exec(
            select(NodeEventTable.seq)
            .where(NodeEventTable.task_id == task_id)
            .order_by(NodeEventTable.seq.desc())
        ).first()
        return rows if rows is not None else 0

    def append(self, event: NodeEvent) -> NodeEvent:
        with self._append_lock:
            next_seq = self.max_seq(event.task_id) + 1
            saved = event.model_copy(update={"seq": next_seq})
            row = _event_to_row(saved)
            self.session.add(row)
            self.session.commit()
            self.session.refresh(row)
            return _row_to_event(row)

    def list_since(self, task_id: str, since_seq: int) -> list[NodeEvent]:
        rows = self.session.exec(
            select(NodeEventTable)
            .where(NodeEventTable.task_id == task_id)
            .where(NodeEventTable.seq > since_seq)
            .order_by(NodeEventTable.seq.asc())
        ).all()
        return [_row_to_event(r) for r in rows]


class ExecutionLeaseConflict(RuntimeError):
    """A live execution lease is owned by another service instance."""


class PendingInterruptConflict(RuntimeError):
    """A different unresolved interrupt already exists for the task."""


class PendingInterruptNotFound(LookupError):
    """The requested durable interrupt does not exist."""


class ReportGenerationConflict(RuntimeError):
    """Automatic retry could duplicate an ambiguous paid report operation."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _row_to_execution_lease(row: ExecutionLeaseTable) -> ExecutionLease:
    return ExecutionLease(
        task_id=row.task_id,
        owner_id=row.owner_id,
        acquired_at=_as_utc(row.acquired_at),
        heartbeat_at=_as_utc(row.heartbeat_at),
        expires_at=_as_utc(row.expires_at),
    )


class ExecutionLeaseRepository:
    def __init__(
        self,
        session: Session,
        *,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.session = session
        self._now = now

    def get(self, task_id: str) -> ExecutionLease | None:
        row = self.session.get(ExecutionLeaseTable, task_id)
        return _row_to_execution_lease(row) if row is not None else None

    def acquire(
        self,
        task_id: str,
        owner_id: str,
        *,
        ttl_seconds: int,
    ) -> ExecutionLease:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        now = _as_utc(self._now())
        expires_at = now + timedelta(seconds=ttl_seconds)
        statement = sqlite_insert(ExecutionLeaseTable).values(
            task_id=task_id,
            owner_id=owner_id,
            acquired_at=now,
            heartbeat_at=now,
            expires_at=expires_at,
        )
        statement = statement.on_conflict_do_update(
            index_elements=[ExecutionLeaseTable.task_id],
            set_={
                "owner_id": owner_id,
                "acquired_at": case(
                    (
                        ExecutionLeaseTable.owner_id == owner_id,
                        ExecutionLeaseTable.acquired_at,
                    ),
                    else_=now,
                ),
                "heartbeat_at": now,
                "expires_at": expires_at,
            },
            where=or_(
                ExecutionLeaseTable.owner_id == owner_id,
                ExecutionLeaseTable.expires_at <= now,
            ),
        )
        result = self.session.exec(statement)
        if result.rowcount != 1:
            self.session.rollback()
            raise ExecutionLeaseConflict(
                f"execution lease for task {task_id} is owned by another runner"
            )
        self.session.commit()
        self.session.expire_all()
        row = self.session.get(ExecutionLeaseTable, task_id)
        assert row is not None
        return _row_to_execution_lease(row)

    def renew(
        self,
        task_id: str,
        owner_id: str,
        *,
        ttl_seconds: int,
    ) -> ExecutionLease:
        row = self.session.get(ExecutionLeaseTable, task_id)
        if row is None or row.owner_id != owner_id:
            raise ExecutionLeaseConflict(
                f"execution lease for task {task_id} is not owned by this runner"
            )
        return self.acquire(task_id, owner_id, ttl_seconds=ttl_seconds)

    def reclaim_orphaned(
        self,
        task_id: str,
        owner_id: str,
        *,
        ttl_seconds: int,
    ) -> ExecutionLease:
        """Acquire an orphan only after its lease expires; never steal live work."""
        return self.acquire(task_id, owner_id, ttl_seconds=ttl_seconds)

    def release(self, task_id: str, owner_id: str) -> None:
        row = self.session.get(ExecutionLeaseTable, task_id)
        if row is None:
            return
        if row.owner_id != owner_id:
            raise ExecutionLeaseConflict(
                f"execution lease for task {task_id} is not owned by this runner"
            )
        self.session.delete(row)
        self.session.commit()


def _row_to_pending_interrupt(row: PendingInterruptTable) -> PendingInterrupt:
    return PendingInterrupt(
        id=row.id,
        task_id=row.task_id,
        node=row.node,
        kind=InterruptKind(row.kind),
        status=InterruptStatus(row.status),
        reason=row.reason,
        required_action=row.required_action,
        risk=row.risk,
        idempotency_key=row.idempotency_key,
        created_at=_as_utc(row.created_at),
        resolved_at=_as_utc(row.resolved_at) if row.resolved_at else None,
        approval_scope=row.approval_scope if isinstance(row.approval_scope, dict) else None,
    )


class PendingInterruptRepository:
    def __init__(
        self,
        session: Session,
        *,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.session = session
        self._now = now

    def get_active(self, task_id: str) -> PendingInterrupt | None:
        row = self.session.exec(
            select(PendingInterruptTable)
            .where(PendingInterruptTable.task_id == task_id)
            .where(PendingInterruptTable.status != InterruptStatus.RESOLVED.value)
            .order_by(PendingInterruptTable.created_at.desc())
        ).first()
        return _row_to_pending_interrupt(row) if row is not None else None

    def get_by_id(self, interrupt_id: str) -> PendingInterrupt | None:
        row = self.session.get(PendingInterruptTable, interrupt_id)
        return _row_to_pending_interrupt(row) if row is not None else None

    def request(
        self,
        *,
        task_id: str,
        node: str,
        kind: InterruptKind,
        reason: str,
        required_action: str,
        risk: str,
        idempotency_key: str,
        status: InterruptStatus = InterruptStatus.REQUESTED,
        approval_scope: dict | None = None,
    ) -> PendingInterrupt:
        existing = self.session.exec(
            select(PendingInterruptTable).where(
                PendingInterruptTable.idempotency_key == idempotency_key
            )
        ).first()
        if existing is not None:
            return _row_to_pending_interrupt(existing)

        active = self.get_active(task_id)
        if active is not None:
            raise PendingInterruptConflict(
                f"task {task_id} already has an unresolved interrupt"
            )

        row = PendingInterruptTable(
            id=uuid.uuid4().hex,
            task_id=task_id,
            node=node,
            kind=kind.value,
            status=status.value,
            approval_scope=approval_scope,
            reason=reason,
            required_action=required_action,
            risk=risk,
            idempotency_key=idempotency_key,
            created_at=_as_utc(self._now()),
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _row_to_pending_interrupt(row)

    def mark_waiting(self, interrupt_id: str) -> PendingInterrupt:
        row = self.session.get(PendingInterruptTable, interrupt_id)
        if row is None:
            raise PendingInterruptNotFound(interrupt_id)
        if row.status != InterruptStatus.RESOLVED.value:
            row.status = InterruptStatus.WAITING_USER.value
            self.session.add(row)
            self.session.commit()
            self.session.refresh(row)
        return _row_to_pending_interrupt(row)

    def mark_resume_pending(self, interrupt_id: str, *, commit: bool = True) -> PendingInterrupt:
        row = self.session.get(PendingInterruptTable, interrupt_id)
        if row is None:
            raise PendingInterruptNotFound(interrupt_id)
        if row.status != InterruptStatus.RESOLVED.value:
            row.status = InterruptStatus.RESUME_PENDING.value
            self.session.add(row)
            if commit:
                self.session.commit()
                self.session.refresh(row)
            else:
                self.session.flush()
        return _row_to_pending_interrupt(row)

    def decide_step(
        self,
        interrupt_id: str,
        *,
        approved: bool,
        replan_reason: str | None = None,
    ) -> PendingInterrupt:
        """Atomically choose approve or reject exactly once for a waiting step.

        Rejection and the task FAILED transition share the same transaction so
        a crash cannot turn an already-rejected side effect back into runnable
        work during startup reconciliation.
        """
        target_status = (
            InterruptStatus.RESUME_PENDING
            if approved
            else InterruptStatus.RESOLVED
        )
        now = _as_utc(self._now())
        result = self.session.exec(
            update(PendingInterruptTable)
            .where(PendingInterruptTable.id == interrupt_id)
            .where(
                PendingInterruptTable.kind
                == InterruptKind.STEP_APPROVAL.value
            )
            .where(
                PendingInterruptTable.status
                == InterruptStatus.WAITING_USER.value
            )
            .values(
                status=target_status.value,
                resolved_at=None if approved else now,
            )
        )
        if result.rowcount != 1:
            self.session.rollback()
            raise PendingInterruptConflict(
                f"interrupt {interrupt_id} already has a durable decision"
            )

        row = self.session.get(PendingInterruptTable, interrupt_id)
        assert row is not None
        task = self.session.get(TaskTable, row.task_id)
        if task is None or task.status != TaskStatus.EXECUTING.value:
            self.session.rollback()
            raise PendingInterruptConflict(
                f"task {row.task_id} is no longer executing"
            )
        if not approved:
            task.status = TaskStatus.FAILED.value
            self.session.add(task)
            if replan_reason:
                self.session.add(PendingInterruptTable(
                    id=uuid.uuid4().hex, task_id=row.task_id, node=row.node,
                    kind=InterruptKind.REPLAN.value,
                    status=InterruptStatus.WAITING_USER.value,
                    reason=replan_reason,
                    required_action="重新规划并批准新计划，再明确开始执行；新对象仍需单独审批",
                    risk="high", idempotency_key=f"{row.id}:rejected:replan",
                    created_at=now,
                ))

        self.session.commit()
        self.session.expire_all()
        decided = self.session.get(PendingInterruptTable, interrupt_id)
        assert decided is not None
        return _row_to_pending_interrupt(decided)

    def handoff_resumed(
        self,
        *,
        old_id: str,
        task_id: str,
        node: str,
        kind: InterruptKind,
        reason: str,
        required_action: str,
        risk: str,
        idempotency_key: str,
        approval_scope: dict | None = None,
    ) -> PendingInterrupt:
        """Replace a resumed approval with a different checkpoint interrupt."""
        old = self.session.get(PendingInterruptTable, old_id)
        if old is None or old.task_id != task_id:
            raise PendingInterruptConflict(
                f"task {task_id} has no matching approval to hand off"
            )
        if old.idempotency_key == idempotency_key:
            return _row_to_pending_interrupt(old)
        existing = self.session.exec(
            select(PendingInterruptTable).where(
                PendingInterruptTable.idempotency_key == idempotency_key
            )
        ).first()
        if old.status != InterruptStatus.RESUME_PENDING.value:
            if (
                existing is not None
                and old.status == InterruptStatus.RESOLVED.value
            ):
                return _row_to_pending_interrupt(existing)
            raise PendingInterruptConflict(
                f"interrupt {old_id} is not a resumed approval"
            )
        try:
            result = self.session.exec(
                update(PendingInterruptTable)
                .where(PendingInterruptTable.id == old_id)
                .where(PendingInterruptTable.task_id == task_id)
                .where(
                    PendingInterruptTable.status
                    == InterruptStatus.RESUME_PENDING.value
                )
                .values(
                    status=InterruptStatus.RESOLVED.value,
                    resolved_at=_as_utc(self._now()),
                )
            )
            if result.rowcount != 1:
                self.session.rollback()
                raced = self.session.exec(
                    select(PendingInterruptTable).where(
                        PendingInterruptTable.idempotency_key == idempotency_key
                    )
                ).first()
                if raced is not None:
                    return _row_to_pending_interrupt(raced)
                raise PendingInterruptConflict(
                    f"interrupt {old_id} changed before handoff"
                )
            if existing is not None:
                self.session.commit()
                self.session.refresh(existing)
                return _row_to_pending_interrupt(existing)
            row = PendingInterruptTable(
                id=uuid.uuid4().hex,
                task_id=task_id,
                node=node,
                kind=kind.value,
                status=InterruptStatus.WAITING_USER.value,
                approval_scope=approval_scope,
                reason=reason,
                required_action=required_action,
                risk=risk,
                idempotency_key=idempotency_key,
                created_at=_as_utc(self._now()),
            )
            self.session.add(row)
            self.session.commit()
            self.session.refresh(row)
            return _row_to_pending_interrupt(row)
        except PendingInterruptConflict:
            raise
        except Exception:
            self.session.rollback()
            raise

    def resolve(self, task_id: str, idempotency_key: str) -> PendingInterrupt:
        row = self.session.exec(
            select(PendingInterruptTable)
            .where(PendingInterruptTable.task_id == task_id)
            .where(PendingInterruptTable.idempotency_key == idempotency_key)
        ).first()
        if row is None:
            raise PendingInterruptNotFound(idempotency_key)
        if row.status != InterruptStatus.RESOLVED.value:
            row.status = InterruptStatus.RESOLVED.value
            row.resolved_at = _as_utc(self._now())
            self.session.add(row)
            self.session.commit()
            self.session.refresh(row)
        return _row_to_pending_interrupt(row)

    def resolve_in_transaction(self, task_id: str, idempotency_key: str) -> None:
        """Mark one interrupt resolved without committing the caller's transaction."""
        row = self.session.exec(
            select(PendingInterruptTable)
            .where(PendingInterruptTable.task_id == task_id)
            .where(PendingInterruptTable.idempotency_key == idempotency_key)
        ).first()
        if row is None or row.status == InterruptStatus.RESOLVED.value:
            return
        row.status = InterruptStatus.RESOLVED.value
        row.resolved_at = _as_utc(self._now())
        self.session.add(row)
        self.session.flush()


def _row_to_repo_card(row: RepoCardTable) -> RepoCard:
    data = dict(row.card_data or {})
    data.setdefault("id", row.id)
    data.setdefault("task_id", row.task_id)
    data.setdefault("repo_url", row.repo_url)
    return RepoCard.model_validate(data)


class RepoCardRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, card: RepoCard) -> RepoCard:
        row = RepoCardTable(
            id=card.id,
            task_id=card.task_id,
            repo_url=card.repo_url,
            card_data=card.model_dump(mode="json"),
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _row_to_repo_card(row)

    def get(self, card_id: str) -> RepoCard | None:
        row = self.session.get(RepoCardTable, card_id)
        return _row_to_repo_card(row) if row else None

    def list_by_task(self, task_id: str) -> list[RepoCard]:
        rows = self.session.exec(
            select(RepoCardTable)
            .where(RepoCardTable.task_id == task_id)
            .order_by(RepoCardTable.created_at.asc())
        ).all()
        return [_row_to_repo_card(r) for r in rows]

    def exists_for_repo(self, task_id: str, repo_url: str) -> bool:
        row = self.session.exec(
            select(RepoCardTable)
            .where(RepoCardTable.task_id == task_id)
            .where(RepoCardTable.repo_url == repo_url)
        ).first()
        return row is not None


def _row_to_evidence(row: EvidenceTable) -> EvidenceItem:
    data = dict(row.evidence_data or {})
    data.setdefault("id", row.id)
    data.setdefault("task_id", row.task_id)
    data.setdefault("source_uri", row.source_uri)
    data.setdefault("locator", row.locator)
    return EvidenceItem.model_validate(data)


class EvidenceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, item: EvidenceItem) -> EvidenceItem:
        row = EvidenceTable(
            id=item.id,
            task_id=item.task_id,
            source_uri=item.source_uri,
            locator=item.locator,
            evidence_data=item.model_dump(mode="json"),
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _row_to_evidence(row)

    def get(self, evidence_id: str) -> EvidenceItem | None:
        row = self.session.get(EvidenceTable, evidence_id)
        return _row_to_evidence(row) if row else None

    def find_by_locator(
        self, task_id: str, source_uri: str, locator: str | None
    ) -> EvidenceItem | None:
        query = (
            select(EvidenceTable)
            .where(EvidenceTable.task_id == task_id)
            .where(EvidenceTable.source_uri == source_uri)
        )
        if locator is None:
            query = query.where(EvidenceTable.locator.is_(None))
        else:
            query = query.where(EvidenceTable.locator == locator)
        row = self.session.exec(query).first()
        return _row_to_evidence(row) if row else None

    def list_by_task(self, task_id: str) -> list[EvidenceItem]:
        rows = self.session.exec(
            select(EvidenceTable)
            .where(EvidenceTable.task_id == task_id)
            .order_by(EvidenceTable.created_at.asc())
        ).all()
        return [_row_to_evidence(r) for r in rows]

    def update_used_by(self, evidence_id: str, used_by: list[str]) -> EvidenceItem | None:
        row = self.session.get(EvidenceTable, evidence_id)
        if row is None:
            return None
        data = dict(row.evidence_data or {})
        data["used_by"] = used_by
        row.evidence_data = data
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _row_to_evidence(row)


def _row_to_report(row: ReportTable) -> Report:
    data = dict(row.report_data or {})
    data.setdefault("id", row.id)
    data.setdefault("task_id", row.task_id)
    data.setdefault("generated_at", row.generated_at)
    return Report.model_validate(data)


class ReportRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_task(self, task_id: str) -> Report | None:
        row = self.session.exec(
            select(ReportTable).where(ReportTable.task_id == task_id)
        ).first()
        return _row_to_report(row) if row else None

    def upsert_by_task(self, report: Report) -> Report:
        existing = self.session.exec(
            select(ReportTable).where(ReportTable.task_id == report.task_id)
        ).first()
        if existing is None:
            row = ReportTable(
                id=report.id,
                task_id=report.task_id,
                report_data=report.model_dump(mode="json"),
                generated_at=report.generated_at,
            )
            self.session.add(row)
        else:
            existing.report_data = report.model_dump(mode="json")
            existing.generated_at = report.generated_at
            self.session.add(existing)
        self.session.commit()
        if existing is None:
            self.session.refresh(row)
            return _row_to_report(row)
        self.session.refresh(existing)
        return _row_to_report(existing)


def _row_to_report_generation_operation(
    row: ReportGenerationOperationTable,
) -> ReportGenerationOperation:
    return ReportGenerationOperation(
        operation_key=row.operation_key,
        task_id=row.task_id,
        owner_id=row.owner_id,
        status=ReportGenerationStatus(row.status),
        started_at=_as_utc(row.started_at),
        completed_at=_as_utc(row.completed_at) if row.completed_at else None,
        report_id=row.report_id,
        error_summary=row.error_summary,
        reader_contract_version=row.reader_contract_version,
    )


class ReportGenerationOperationRepository:
    def __init__(
        self,
        session: Session,
        *,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.session = session
        self._now = now

    def get(self, operation_key: str) -> ReportGenerationOperation | None:
        row = self.session.get(ReportGenerationOperationTable, operation_key)
        return _row_to_report_generation_operation(row) if row else None

    def bind_reader_contract_mode(
        self,
        *,
        task_id: str,
        operation_key: str,
        owner_id: str,
        mode: str,
    ) -> str:
        """Keep the mode written on the first attempt. Resume must not reread settings."""
        row = self.session.get(ReportGenerationOperationTable, operation_key)
        if row is None:
            self.session.add(
                ReportGenerationOperationTable(
                    operation_key=operation_key,
                    task_id=task_id,
                    owner_id=owner_id,
                    status=ReportGenerationStatus.RUNNING.value,
                    started_at=_as_utc(self._now()),
                    reader_contract_version=mode,
                )
            )
            self.session.commit()
            return mode
        if row.reader_contract_version:
            return row.reader_contract_version
        # Rows created before the binding column stay on the legacy read.
        # Resume must not copy the current environment onto them.
        return "legacy"

    def claim(
        self,
        task_id: str,
        operation_key: str,
        owner_id: str,
    ) -> ReportGenerationOperation:
        now = _as_utc(self._now())
        result = self.session.exec(
            sqlite_insert(ReportGenerationOperationTable)
            .values(
                operation_key=operation_key,
                task_id=task_id,
                owner_id=owner_id,
                status=ReportGenerationStatus.RUNNING.value,
                started_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=[ReportGenerationOperationTable.operation_key]
            )
        )
        self.session.commit()
        self.session.expire_all()
        row = self.session.get(ReportGenerationOperationTable, operation_key)
        assert row is not None
        operation = _row_to_report_generation_operation(row)
        if result.rowcount == 1:
            return operation
        if operation.status is ReportGenerationStatus.COMPLETED:
            return operation
        raise ReportGenerationConflict(
            "report generation has an ambiguous prior attempt; manual recovery "
            "is required before another paid model call"
        )

    def complete(
        self,
        operation_key: str,
        owner_id: str,
        *,
        report_id: str,
    ) -> ReportGenerationOperation:
        now = _as_utc(self._now())
        result = self.session.exec(
            update(ReportGenerationOperationTable)
            .where(
                ReportGenerationOperationTable.operation_key == operation_key
            )
            .where(ReportGenerationOperationTable.owner_id == owner_id)
            .where(
                ReportGenerationOperationTable.status
                == ReportGenerationStatus.RUNNING.value
            )
            .values(
                status=ReportGenerationStatus.COMPLETED.value,
                completed_at=now,
                report_id=report_id,
                error_summary=None,
            )
        )
        if result.rowcount != 1:
            self.session.rollback()
            existing = self.get(operation_key)
            if (
                existing is not None
                and existing.status is ReportGenerationStatus.COMPLETED
                and existing.report_id == report_id
            ):
                return existing
            raise ReportGenerationConflict(
                f"report generation operation {operation_key} changed owner or state"
            )
        self.session.commit()
        self.session.expire_all()
        completed = self.session.get(
            ReportGenerationOperationTable,
            operation_key,
        )
        assert completed is not None
        return _row_to_report_generation_operation(completed)

    def mark_needs_review(
        self,
        operation_key: str,
        owner_id: str,
        error_summary: str,
    ) -> ReportGenerationOperation:
        result = self.session.exec(
            update(ReportGenerationOperationTable)
            .where(
                ReportGenerationOperationTable.operation_key == operation_key
            )
            .where(ReportGenerationOperationTable.owner_id == owner_id)
            .where(
                ReportGenerationOperationTable.status
                == ReportGenerationStatus.RUNNING.value
            )
            .values(
                status=ReportGenerationStatus.NEEDS_REVIEW.value,
                error_summary=error_summary[:500],
            )
        )
        if result.rowcount != 1:
            self.session.rollback()
            raise ReportGenerationConflict(
                f"report generation operation {operation_key} changed owner or state"
            )
        self.session.commit()
        self.session.expire_all()
        row = self.session.get(ReportGenerationOperationTable, operation_key)
        assert row is not None
        return _row_to_report_generation_operation(row)

    def reconcile_completed(
        self,
        operation_key: str,
        *,
        report_id: str,
    ) -> ReportGenerationOperation | None:
        row = self.session.get(ReportGenerationOperationTable, operation_key)
        if row is None:
            return None
        if (
            row.status != ReportGenerationStatus.COMPLETED.value
            or row.report_id != report_id
        ):
            row.status = ReportGenerationStatus.COMPLETED.value
            row.completed_at = _as_utc(self._now())
            row.report_id = report_id
            row.error_summary = None
            self.session.add(row)
            self.session.commit()
            self.session.refresh(row)
        return _row_to_report_generation_operation(row)

    def apply_terminal(
        self,
        *,
        operation_key: str,
        task_id: str,
        status: str,
        completed_at: datetime,
        report_id: str | None = None,
        error_summary: str | None = None,
        started_at: datetime | None = None,
    ) -> None:
        """Flush one legal reader transition. A missing row is inserted.

        The stored reader contract version is left untouched. A new row does
        not copy the current process mode.
        """
        row = self.session.get(ReportGenerationOperationTable, operation_key)
        if row is None:
            self.session.add(
                ReportGenerationOperationTable(
                    operation_key=operation_key,
                    task_id=task_id,
                    owner_id="reader-pipeline",
                    status=status,
                    started_at=_as_utc(started_at or completed_at),
                    completed_at=_as_utc(completed_at),
                    report_id=(
                        report_id
                        if status == ReportGenerationStatus.COMPLETED.value
                        else None
                    ),
                    error_summary=(
                        None
                        if status == ReportGenerationStatus.COMPLETED.value
                        else error_summary
                    ),
                    reader_contract_version=None,
                )
            )
            self.session.flush()
            return
        values: dict[str, object] = {
            "status": status,
            "completed_at": _as_utc(completed_at),
        }
        if status == ReportGenerationStatus.COMPLETED.value:
            values["report_id"] = report_id
            values["error_summary"] = None
            legal = or_(
                ReportGenerationOperationTable.status.in_(
                    [
                        ReportGenerationStatus.RUNNING.value,
                        ReportGenerationStatus.NEEDS_REVIEW.value,
                        ReportGenerationStatus.FAILED.value,
                    ]
                ),
                (
                    (ReportGenerationOperationTable.status == status)
                    & (ReportGenerationOperationTable.report_id == report_id)
                ),
            )
        else:
            values["error_summary"] = error_summary
            # Completed stays completed while its report snapshot row still loads.
            report_missing = ~exists(
                select(ReportSnapshotTable.id)
                .where(
                    ReportSnapshotTable.id == ReportGenerationOperationTable.report_id
                )
                .where(
                    ReportSnapshotTable.task_id == ReportGenerationOperationTable.task_id
                )
                .correlate(ReportGenerationOperationTable)
            )
            legal = or_(
                ReportGenerationOperationTable.status.in_(
                    [
                        ReportGenerationStatus.RUNNING.value,
                        ReportGenerationStatus.NEEDS_REVIEW.value,
                        ReportGenerationStatus.FAILED.value,
                    ]
                ),
                and_(
                    ReportGenerationOperationTable.status
                    == ReportGenerationStatus.COMPLETED.value,
                    report_missing,
                ),
            )
        result = self.session.exec(
            update(ReportGenerationOperationTable)
            .where(ReportGenerationOperationTable.operation_key == operation_key)
            .where(legal)
            .values(**values)
        )
        if result.rowcount != 1:
            raise OperationCloseRejected("report operation close rejected")
        self.session.flush()


def _row_to_report_seed(row: ReportSectionSeedTable) -> ReportSectionSeed:
    data = dict(row.seed_data or {})
    data.setdefault("id", row.id)
    data.setdefault("task_id", row.task_id)
    data.setdefault("section_key", row.section_key)
    data.setdefault("node", row.node)
    data.setdefault("created_at", row.created_at)
    data.setdefault("updated_at", row.updated_at)
    return ReportSectionSeed.model_validate(data)


class ReportSectionSeedRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_by_task(self, task_id: str) -> list[ReportSectionSeed]:
        rows = self.session.exec(
            select(ReportSectionSeedTable)
            .where(ReportSectionSeedTable.task_id == task_id)
            .order_by(ReportSectionSeedTable.created_at.asc())
        ).all()
        return [_row_to_report_seed(r) for r in rows]

    def list_by_task_and_section(
        self, task_id: str, section_key: str
    ) -> list[ReportSectionSeed]:
        rows = self.session.exec(
            select(ReportSectionSeedTable)
            .where(ReportSectionSeedTable.task_id == task_id)
            .where(ReportSectionSeedTable.section_key == section_key)
            .order_by(ReportSectionSeedTable.created_at.asc())
        ).all()
        return [_row_to_report_seed(r) for r in rows]

    def upsert(self, seed: ReportSectionSeed) -> ReportSectionSeed:
        existing = self.session.exec(
            select(ReportSectionSeedTable)
            .where(ReportSectionSeedTable.task_id == seed.task_id)
            .where(ReportSectionSeedTable.section_key == seed.section_key)
            .where(ReportSectionSeedTable.node == seed.node)
        ).first()

        payload = seed.model_dump(mode="json")
        if existing is None:
            row = ReportSectionSeedTable(
                id=seed.id,
                task_id=seed.task_id,
                section_key=seed.section_key,
                node=seed.node,
                seed_data=payload,
                created_at=seed.created_at,
                updated_at=seed.updated_at,
            )
            self.session.add(row)
            self.session.commit()
            self.session.refresh(row)
            return _row_to_report_seed(row)

        payload["id"] = existing.id
        payload["created_at"] = (
            existing.created_at.isoformat()
            if hasattr(existing.created_at, "isoformat")
            else existing.created_at
        )
        existing.seed_data = payload
        existing.updated_at = seed.updated_at
        self.session.add(existing)
        self.session.commit()
        self.session.refresh(existing)
        return _row_to_report_seed(existing)

    def delete_by_task(self, task_id: str) -> None:
        rows = self.session.exec(
            select(ReportSectionSeedTable).where(
                ReportSectionSeedTable.task_id == task_id
            )
        ).all()
        for row in rows:
            self.session.delete(row)
        self.session.commit()


def _row_to_comparison(row: ComparisonTable) -> ComparisonMatrix:
    data = dict(row.comparison_data or {})
    data.setdefault("id", row.id)
    data.setdefault("task_id", row.task_id)
    data.setdefault("generated_at", row.generated_at)
    return ComparisonMatrix.model_validate(data)


class ComparisonRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_task(self, task_id: str) -> ComparisonMatrix | None:
        row = self.session.exec(
            select(ComparisonTable).where(ComparisonTable.task_id == task_id)
        ).first()
        return _row_to_comparison(row) if row else None

    def delete_by_task(self, task_id: str) -> None:
        row = self.session.exec(
            select(ComparisonTable).where(ComparisonTable.task_id == task_id)
        ).first()
        if row is not None:
            self.session.delete(row)
            self.session.commit()

    def upsert_by_task(self, matrix: ComparisonMatrix) -> ComparisonMatrix:
        existing = self.session.exec(
            select(ComparisonTable).where(ComparisonTable.task_id == matrix.task_id)
        ).first()
        if existing is None:
            row = ComparisonTable(
                id=matrix.id,
                task_id=matrix.task_id,
                comparison_data=matrix.model_dump(mode="json"),
                generated_at=matrix.generated_at,
            )
            self.session.add(row)
        else:
            existing.comparison_data = matrix.model_dump(mode="json")
            existing.generated_at = matrix.generated_at
            self.session.add(existing)
        self.session.commit()
        if existing is None:
            self.session.refresh(row)
            return _row_to_comparison(row)
        self.session.refresh(existing)
        return _row_to_comparison(existing)


def _row_to_reproducibility(row: ReproducibilityTable) -> ReproducibilityReport:
    data = dict(row.report_data or {})
    data.setdefault("id", row.id)
    data.setdefault("task_id", row.task_id)
    data.setdefault("generated_at", row.generated_at)
    return ReproducibilityReport.model_validate(data)


class ReproducibilityRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_task(self, task_id: str) -> ReproducibilityReport | None:
        row = self.session.exec(
            select(ReproducibilityTable).where(ReproducibilityTable.task_id == task_id)
        ).first()
        return _row_to_reproducibility(row) if row else None

    def upsert_by_task(self, report: ReproducibilityReport) -> ReproducibilityReport:
        existing = self.session.exec(
            select(ReproducibilityTable).where(
                ReproducibilityTable.task_id == report.task_id
            )
        ).first()
        if existing is None:
            row = ReproducibilityTable(
                id=report.id,
                task_id=report.task_id,
                report_data=report.model_dump(mode="json"),
                generated_at=report.generated_at,
            )
            self.session.add(row)
        else:
            existing.report_data = report.model_dump(mode="json")
            existing.generated_at = report.generated_at
            self.session.add(existing)
        self.session.commit()
        if existing is None:
            self.session.refresh(row)
            return _row_to_reproducibility(row)
        self.session.refresh(existing)
        return _row_to_reproducibility(existing)
