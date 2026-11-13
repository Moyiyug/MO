"""GET /api/tasks/{id} projects a public blocking reason without new columns."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Session

from mo_api.models.enums import NodeStatus, TaskStatus
from mo_api.models.events import NodeEvent
from mo_api.models.execution_control import InterruptKind, InterruptStatus
from mo_api.storage.repositories import (
    EventRepository,
    PendingInterruptRepository,
    TaskRepository,
)
from mo_api.storage.tables import ExecutionBoundaryTable


async def test_new_task_blocking_is_null(client, created_task_id) -> None:
    response = await client.get(f"/api/tasks/{created_task_id}")
    assert response.status_code == 200
    assert response.json()["blocking"] is None


async def test_scope_get_is_read_only_and_api_rejects_unbound_or_stale_approval(client, created_task_id, engine, monkeypatch):
    from mo_api.models.step_approval import capture_step_scope
    from mo_api.services.execution_service import ExecutionService
    scope = capture_step_scope({"action": "smoke_test", "targets": [{"repo_url": "https://github.com/o/r", "command": "python --version"}]})
    with Session(engine) as session:
        TaskRepository(session).update_status(created_task_id, TaskStatus.EXECUTING)
        pending = PendingInterruptRepository(session).request(
            task_id=created_task_id, node="sandbox_runner", kind=InterruptKind.STEP_APPROVAL,
            reason="review commands", required_action="approve", risk="high",
            idempotency_key="api-object", status=InterruptStatus.WAITING_USER,
            approval_scope=scope.model_dump(mode="json"),
        )
    url = f"/api/tasks/{created_task_id}"
    first = (await client.get(url)).json()["blocking"]
    assert first["approval_scope"] == scope.model_dump(mode="json")
    assert first["interrupt_id"] == pending.id
    assert (await client.get(url)).json()["blocking"] == first
    approve_url = f"{url}/steps/sandbox_runner/approve"
    for body in [{"approved": True}, {"approved": True, "interrupt_id": "old", "approval_fingerprint": scope.fingerprint}, {"approved": True, "interrupt_id": pending.id, "approval_fingerprint": "old"}]:
        assert (await client.post(approve_url, json=body)).status_code == 409
    with Session(engine) as session:
        assert PendingInterruptRepository(session).get_active(created_task_id).status is InterruptStatus.WAITING_USER
    monkeypatch.setattr(ExecutionService, "_schedule_run", lambda *a, **kw: True)
    response = await client.post(approve_url, json={"approved": True, "interrupt_id": pending.id, "approval_fingerprint": scope.fingerprint})
    assert response.status_code == 200
    assert response.json()["status"] == "resume_pending"


async def test_waiting_step_approval_projects_kind_and_node(
    client, created_task_id, engine
) -> None:
    with Session(engine) as session:
        PendingInterruptRepository(session).request(
            task_id=created_task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="repository clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key=f"{created_task_id}:repo_ingest:1",
            status=InterruptStatus.WAITING_USER,
        )

    response = await client.get(f"/api/tasks/{created_task_id}")
    blocking = response.json()["blocking"]
    assert blocking["kind"] == "step_approval"
    assert blocking["node"] == "repo_ingest"
    assert blocking["required_action"] == "approve or reject"


async def test_open_replan_projects_kind(client, created_task_id, engine) -> None:
    with Session(engine) as session:
        PendingInterruptRepository(session).request(
            task_id=created_task_id,
            node="plan_review",
            kind=InterruptKind.REPLAN,
            reason="the plan no longer matches the evidence",
            required_action="approve a new plan",
            risk="low",
            idempotency_key=f"{created_task_id}:replan:1",
            status=InterruptStatus.WAITING_USER,
        )

    response = await client.get(f"/api/tasks/{created_task_id}")
    blocking = response.json()["blocking"]
    assert blocking["kind"] == "replan"
    assert blocking["node"] == "plan_review"


async def test_open_report_recovery_projects_failure_code(
    client, valid_task_payload, engine
) -> None:
    created = await client.post("/api/tasks", json=valid_task_payload)
    assert created.status_code == 201
    task_id = created.json()["task_id"]
    with Session(engine) as session:
        recovery = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="report_writer",
            kind=InterruptKind.REPORT_RECOVERY,
            reason="report generation needs a decision",
            required_action="choose a recovery action",
            risk="medium",
            idempotency_key=f"{task_id}:report:1",
            status=InterruptStatus.WAITING_USER,
        )
        session.add(
            ExecutionBoundaryTable(
                interrupt_id=recovery.id,
                task_id=task_id,
                plan_version=1,
                input_fingerprint="sha256:frozen",
                failure_code="MODEL_OUTCOME_UNKNOWN",
            )
        )
        session.commit()

    response = await client.get(f"/api/tasks/{task_id}")
    blocking = response.json()["blocking"]
    assert blocking["kind"] == "report_recovery"
    assert blocking["node"] == "report_writer"
    assert blocking["reason_code"] == "MODEL_OUTCOME_UNKNOWN"


async def test_executing_task_without_interrupt_has_no_blocking(
    client, created_task_id, engine
) -> None:
    with Session(engine) as session:
        TaskRepository(session).update_status(created_task_id, TaskStatus.EXECUTING)

    response = await client.get(f"/api/tasks/{created_task_id}")
    assert response.json()["status"] == "EXECUTING"
    assert response.json()["blocking"] is None


async def test_failed_task_sanitizes_path_and_api_key(
    client, created_task_id, engine
) -> None:
    with Session(engine) as session:
        TaskRepository(session).update_status(created_task_id, TaskStatus.FAILED)
        EventRepository(session).append(
            NodeEvent(
                task_id=created_task_id,
                seq=0,
                node="report_writer",
                status=NodeStatus.FAILED,
                error_message="failed at /home/user/secret/path api_key=abc123",
                created_at=datetime.now(timezone.utc),
            )
        )

    response = await client.get(f"/api/tasks/{created_task_id}")
    blocking = response.json()["blocking"]
    assert blocking["kind"] == "failure"
    assert blocking["node"] == "report_writer"
    assert "/home/user" not in blocking["reason"]
    assert "abc123" not in blocking["reason"]


async def test_approved_step_is_not_reported_as_blocking_while_it_resumes(
    client, created_task_id, engine
) -> None:
    """After approval the interrupt stays resume_pending until the node finishes.

    The UI must not ask for approval again (a second approve returns 409).
    """
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        pending = repo.request(
            task_id=created_task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="INDEX_EXPANSION_APPROVAL_REQUIRED",
            required_action="approve",
            risk="medium",
            idempotency_key=f"{created_task_id}:repo_ingest:resume",
            status=InterruptStatus.WAITING_USER,
        )
        repo.mark_resume_pending(pending.id)

    response = await client.get(f"/api/tasks/{created_task_id}")
    assert response.json()["blocking"] is None
