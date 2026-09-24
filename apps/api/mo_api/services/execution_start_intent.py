"""Explicit execution permission. Approval alone never creates one."""

from __future__ import annotations

import hashlib
import json
from uuid import uuid4

from sqlalchemy import or_
from sqlmodel import Session, select

from ..models.report_recovery import ExecuteStartRequest
from ..storage.tables import ExecutionStartIntentTable


class StartIntentConflict(Exception):
    pass


def _hash(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def record_start_intent(
    session: Session,
    *,
    task_id: str,
    plan_version: int | None,
    interrupt_id: str | None,
    input_fingerprint: str,
    idempotency_key: str,
    approved_budget_id: str | None = None,
) -> ExecutionStartIntentTable:
    payload = {
        "task_id": task_id,
        "plan_version": plan_version,
        "interrupt_id": interrupt_id,
        "input_fingerprint": input_fingerprint,
        "approved_budget_id": approved_budget_id,
    }
    payload_hash = _hash(payload)
    existing = session.exec(
        select(ExecutionStartIntentTable).where(
            ExecutionStartIntentTable.task_id == task_id,
            ExecutionStartIntentTable.idempotency_key == idempotency_key,
        )
    ).first()
    if existing is not None:
        if existing.payload_hash != payload_hash:
            raise StartIntentConflict("start intent idempotency key was reused")
        return existing
    row = ExecutionStartIntentTable(
        id=uuid4().hex,
        task_id=task_id,
        plan_version=plan_version,
        interrupt_id=interrupt_id,
        input_fingerprint=input_fingerprint,
        approved_budget_id=approved_budget_id,
        idempotency_key=idempotency_key,
        payload_hash=payload_hash,
        status="claimed",
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def claimed_start_intent(
    session: Session,
    task_id: str,
    interrupt_id: str,
) -> ExecutionStartIntentTable | None:
    return session.exec(
        select(ExecutionStartIntentTable).where(
            ExecutionStartIntentTable.task_id == task_id,
            ExecutionStartIntentTable.interrupt_id == interrupt_id,
            or_(
                ExecutionStartIntentTable.status == "requested",
                ExecutionStartIntentTable.status == "claimed",
            ),
        )
    ).first()


def public_execution_context(session: Session, task_id: str) -> dict[str, object] | None:
    from ..models.execution_control import InterruptKind, InterruptStatus
    from ..storage.repositories import PendingInterruptRepository
    from ..storage.tables import ExecutionBoundaryTable

    pending = PendingInterruptRepository(session).get_active(task_id)
    if pending is None or pending.kind not in {
        InterruptKind.REPLAN,
        InterruptKind.REPORT_RECOVERY,
    }:
        return None
    if pending.status not in {InterruptStatus.RESUME_PENDING, InterruptStatus.WAITING_USER}:
        return None
    boundary = session.get(ExecutionBoundaryTable, pending.id)
    if boundary is None:
        return None
    return {
        "interrupt_id": pending.id,
        "expected_plan_version": boundary.plan_version,
        "expected_input_fingerprint": boundary.input_fingerprint,
    }
