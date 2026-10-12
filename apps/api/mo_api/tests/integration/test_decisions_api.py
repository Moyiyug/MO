"""POST /decisions uses a signed token and problem+json errors."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Session

from mo_api.main import create_app
from mo_api.models.enums import TaskStatus
from mo_api.storage.tables import ExecutionBoundaryTable, PendingInterruptTable, TaskTable

_FINGERPRINT = "sha256:" + "d" * 64


def _seed(
    engine,
    task_id: str,
    failure_code: str,
    failure_data: dict,
    *,
    status: str = TaskStatus.EXECUTING.value,
) -> None:
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="理解仓库",
                repo_urls=["https://github.com/o/r"],
                paper_urls=[],
                status=status,
                permissions={"allow_repo_clone": True},
                created_at=now,
            )
        )
        session.add(
            PendingInterruptTable(
                id=f"{task_id}-int",
                task_id=task_id,
                node="report_writer",
                kind="report_recovery",
                status="waiting_user",
                reason="safe",
                required_action="safe",
                risk="medium",
                idempotency_key=f"{task_id}:interrupt",
                created_at=now,
            )
        )
        session.add(
            ExecutionBoundaryTable(
                interrupt_id=f"{task_id}-int",
                task_id=task_id,
                plan_version=1,
                input_fingerprint=_FINGERPRINT,
                failure_code=failure_code,
                failure_data=failure_data,
            )
        )
        session.commit()


async def _token(client, task_id: str, action: str) -> str:
    progress = await client.get(f"/api/tasks/{task_id}/report/progress")
    assert progress.status_code == 200
    recovery = progress.json()["recovery"]
    assert recovery is not None
    match = next(item for item in recovery["available_actions"] if item["action"] == action)
    return match["decision_token"]


def _tamper_signature(token: str) -> str:
    """Change the first signature character. The final base64 character can
    leave two unused bits, so flipping only that character may decode the same."""
    payload, signature = token.split(".", 1)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    replacement = alphabet[(alphabet.index(signature[0]) + 1) % len(alphabet)]
    return f"{payload}.{replacement}{signature[1:]}"


async def test_reject_uses_the_progress_token(client, engine) -> None:
    task_id = "decision-reject"
    _seed(engine, task_id, "EVIDENCE_INSUFFICIENT", {"issue_codes": ["EMPTY_SUPPORT_PACKET"]})
    token = await _token(client, task_id, "reject")
    response = await client.post(
        f"/api/tasks/{task_id}/decisions",
        json={"decision_token": token, "action": "reject"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["execution_started"] is False
    assert body["decision"]["status"] == "rejected"
    assert token not in response.text


async def test_tampered_token_is_problem_json(client, engine) -> None:
    task_id = "decision-tamper"
    _seed(engine, task_id, "EVIDENCE_INSUFFICIENT", {"issue_codes": ["EMPTY_SUPPORT_PACKET"]})
    token = await _token(client, task_id, "reject")
    response = await client.post(
        f"/api/tasks/{task_id}/decisions",
        json={"decision_token": _tamper_signature(token), "action": "reject"},
    )
    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["code"] == "TOKEN_SIGNATURE_INVALID"
    assert token not in response.text
    assert _FINGERPRINT not in response.text


async def test_action_mismatch_is_rejected(client, engine) -> None:
    task_id = "decision-mismatch"
    _seed(engine, task_id, "EVIDENCE_INSUFFICIENT", {"issue_codes": ["EMPTY_SUPPORT_PACKET"]})
    token = await _token(client, task_id, "reject")
    response = await client.post(
        f"/api/tasks/{task_id}/decisions",
        json={"decision_token": token, "action": "request_replan"},
    )
    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "TOKEN_ACTION_MISMATCH"
    assert token not in response.text


async def test_paid_action_requires_budget_then_charge_ack(client, engine) -> None:
    task_id = "decision-paid"
    _seed(engine, task_id, "MODEL_OUTCOME_UNKNOWN", {"request_state": "unknown"})
    token = await _token(client, task_id, "approve_retry")
    missing_budget = await client.post(
        f"/api/tasks/{task_id}/decisions",
        json={"decision_token": token, "action": "approve_retry"},
    )
    assert missing_budget.status_code == 428
    assert missing_budget.headers["content-type"].startswith("application/problem+json")
    assert missing_budget.json()["required_inputs"] == ["budget"]

    missing_ack = await client.post(
        f"/api/tasks/{task_id}/decisions",
        json={
            "decision_token": token,
            "action": "approve_retry",
            "budget": {
                "max_logical_calls": 2,
                "max_transport_attempts": 2,
                "max_wall_seconds": 240,
            },
        },
    )
    assert missing_ack.status_code == 428
    assert missing_ack.json()["code"] == "RECOVERY_ACK_REQUIRED"
    assert missing_ack.json()["required_inputs"] == ["charge_ack"]
    assert token not in missing_ack.text


async def test_same_token_is_idempotent(client, engine) -> None:
    task_id = "decision-idem"
    _seed(engine, task_id, "EVIDENCE_INSUFFICIENT", {"issue_codes": ["EMPTY_SUPPORT_PACKET"]})
    token = await _token(client, task_id, "reject")
    payload = {"decision_token": token, "action": "reject"}
    first = await client.post(f"/api/tasks/{task_id}/decisions", json=payload)
    second = await client.post(f"/api/tasks/{task_id}/decisions", json=payload)
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["decision"]["request_id"] == second.json()["decision"]["request_id"]
    assert second.json()["decision"]["status"] == "rejected"


async def test_missing_token_is_a_format_error(client) -> None:
    response = await client.post(
        "/api/tasks/decision-missing/decisions",
        json={"action": "reject"},
    )
    assert response.status_code == 422
    assert "problem+json" not in response.headers["content-type"]
    assert response.json()["error"] == "validation_error"


async def test_start_execution_defaults_off(client, engine) -> None:
    budget = {
        "max_logical_calls": 2,
        "max_transport_attempts": 2,
        "max_wall_seconds": 240,
    }
    held = "decision-held"
    _seed(
        engine,
        held,
        "EVIDENCE_INSUFFICIENT",
        {"issue_codes": ["REQUIREMENT_UNSATISFIED"]},
        status=TaskStatus.WAITING_USER_APPROVAL.value,
    )
    held_token = await _token(client, held, "choose_bounded_report")
    held_response = await client.post(
        f"/api/tasks/{held}/decisions",
        json={"decision_token": held_token, "action": "choose_bounded_report", "budget": budget},
    )
    assert held_response.status_code == 200
    assert held_response.json()["execution_started"] is False
    held_task = await client.get(f"/api/tasks/{held}")
    assert held_task.json()["status"] == TaskStatus.PLAN_APPROVED.value

    started = "decision-started"
    _seed(
        engine,
        started,
        "EVIDENCE_INSUFFICIENT",
        {"issue_codes": ["REQUIREMENT_UNSATISFIED"]},
        status=TaskStatus.WAITING_USER_APPROVAL.value,
    )
    started_token = await _token(client, started, "choose_bounded_report")
    started_response = await client.post(
        f"/api/tasks/{started}/decisions",
        json={
            "decision_token": started_token,
            "action": "choose_bounded_report",
            "budget": budget,
            "start_execution": True,
        },
    )
    assert started_response.status_code == 200
    assert started_response.json()["execution_started"] is True
    started_task = await client.get(f"/api/tasks/{started}")
    assert started_task.json()["status"] == TaskStatus.EXECUTING.value


def test_openapi_declares_decision_problems_and_deprecates_recovery() -> None:
    spec = create_app().openapi()
    responses = spec["paths"]["/api/tasks/{task_id}/decisions"]["post"]["responses"]
    for code in ("404", "409", "428"):
        assert code in responses
    recovery = spec["paths"]["/api/tasks/{task_id}/report/recovery"]["post"]
    assert recovery["deprecated"] is True
    for code in ("404", "409", "422"):
        assert code in recovery["responses"]
