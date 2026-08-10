from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from mo_api.storage.tables import ResearchGenerationOperationTable


async def test_report_progress_is_read_only_and_available_before_generation(
    client,
    created_task_id: str,
    engine,
) -> None:
    response = await client.get(
        f"/api/tasks/{created_task_id}/report/progress"
    )

    assert response.status_code == 200
    assert response.json()["status"] == "not_started"

    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.add(
            ResearchGenerationOperationTable(
                operation_key=(
                    f"{created_task_id}:workflow:v3:progress-fixture"
                ),
                task_id=created_task_id,
                owner="fixture-owner",
                target_kind="report",
                target_key="full",
                input_fingerprint="sha256:fixture",
                status="running",
                started_at=now - timedelta(minutes=2),
            )
        )
        session.commit()

    running = await client.get(
        f"/api/tasks/{created_task_id}/report/progress"
    )

    assert running.status_code == 200
    payload = running.json()
    assert payload["status"] == "running"
    assert payload["phase"] == "artifact_preparation"
    assert payload["can_leave_page"] is True
    assert "operation_key" not in payload
    assert "model_profile_id" not in payload


async def test_report_progress_requires_an_existing_task(client) -> None:
    response = await client.get("/api/tasks/missing/report/progress")

    assert response.status_code == 404
