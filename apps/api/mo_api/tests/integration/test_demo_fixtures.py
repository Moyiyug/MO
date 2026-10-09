"""DemoMode 集成测试（F-014）。"""

from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.demo.fixtures import DEMO_TASK_ID
from mo_api.models.enums import TaskStatus
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.demo_service import DemoService
from mo_api.storage.repositories import (
    ComparisonRepository,
    EventRepository,
    EvidenceRepository,
    ReportRepository,
    TaskRepository,
)


@pytest.mark.asyncio
async def test_seed_demo_offline_readable(client, engine) -> None:
    with Session(engine) as session:
        resp = await DemoService(session).seed_demo_task()
        assert resp.task_id == DEMO_TASK_ID
        assert resp.status is TaskStatus.DONE

    r = await client.get(f"/api/tasks/{DEMO_TASK_ID}")
    assert r.status_code == 200
    assert r.json()["status"] == "DONE"

    report = await client.get(f"/api/tasks/{DEMO_TASK_ID}/report")
    assert report.status_code == 200
    assert report.json()["task_id"] == DEMO_TASK_ID
    assert report.json()["markdown"]

    artifacts = await client.get(f"/api/tasks/{DEMO_TASK_ID}/artifacts")
    assert artifacts.status_code == 200
    assert {item["artifact_type"] for item in artifacts.json()} == {
        artifact_type.value for artifact_type in ArtifactType
    }

    versions = await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/versions")
    assert versions.status_code == 200
    assert len(versions.json()) >= 2

    quality = await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/quality")
    assert quality.status_code == 200
    confirmed = next(
        item for item in versions.json() if item["status"] == "confirmed"
    )
    assert quality.json()["snapshot_id"] == confirmed["id"]

    comparison = await client.get(f"/api/tasks/{DEMO_TASK_ID}/comparison")
    assert comparison.status_code == 200
    assert len(comparison.json()["repo_urls"]) == 2

    evidence = await client.get(f"/api/tasks/{DEMO_TASK_ID}/evidence")
    assert evidence.status_code == 200
    assert len(evidence.json()) >= 5

    with Session(engine) as session:
        events = EventRepository(session).list_since(DEMO_TASK_ID, 0)
        assert len(events) >= 1


@pytest.mark.asyncio
async def test_demo_seed_endpoint_idempotent(client) -> None:
    r1 = await client.post("/api/demo/seed")
    assert r1.status_code == 200
    r2 = await client.post("/api/demo/seed")
    assert r2.status_code == 200
    assert r1.json()["task_id"] == r2.json()["task_id"] == DEMO_TASK_ID

    versions = await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/versions")
    assert versions.status_code == 200
    assert len(versions.json()) >= 2


@pytest.mark.asyncio
async def test_demo_done_has_confirmed_reader_ready_snapshot(client, engine) -> None:
    with Session(engine) as session:
        await DemoService(session).seed_demo_task()
    task = (await client.get(f"/api/tasks/{DEMO_TASK_ID}")).json()
    assert task["status"] == "DONE"
    versions = (await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/versions")).json()
    latest = max(versions, key=lambda item: item["version"])
    assert latest["status"] == "confirmed"
    detail = (
        await client.get(
            f"/api/tasks/{DEMO_TASK_ID}/report/versions/{latest['version']}"
        )
    ).json()
    assert detail["reader_ready"] is True


@pytest.mark.asyncio
async def test_demo_seed_twice_does_not_add_snapshots(client, engine) -> None:
    with Session(engine) as session:
        await DemoService(session).seed_demo_task()
    first = (await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/versions")).json()
    with Session(engine) as session:
        await DemoService(session).seed_demo_task()
    second = (await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/versions")).json()
    assert len(second) == len(first)
    assert (await client.get(f"/api/tasks/{DEMO_TASK_ID}")).json()["status"] == "DONE"


@pytest.mark.asyncio
async def test_demo_confirm_report_endpoint(client, engine) -> None:
    with Session(engine) as session:
        resp = await DemoService(session).seed_demo_task(confirm=False)
        assert resp.status is TaskStatus.REVIEW_REQUIRED
    r = await client.post(f"/api/tasks/{DEMO_TASK_ID}/confirm-report")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "DONE"


@pytest.mark.asyncio
async def test_task_rerun_clones_new_task(client, created_task_id) -> None:
    r = await client.post(f"/api/tasks/{created_task_id}/rerun")
    assert r.status_code == 201
    body = r.json()
    assert body["task_id"] != created_task_id
    assert body["status"] == "PLANNING"

    detail = await client.get(f"/api/tasks/{body['task_id']}")
    assert detail.status_code == 200
    original = await client.get(f"/api/tasks/{created_task_id}")
    assert detail.json()["goal"] == original.json()["goal"]
