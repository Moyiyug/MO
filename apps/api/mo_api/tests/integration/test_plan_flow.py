"""PlanMode API 集成测试（PRD F-002 / F-003）。"""

from __future__ import annotations

import asyncio

import pytest
from sqlmodel import Session

from mo_api.adapters.repo_ingest import GitingestAdapter
from mo_api.models.enums import NodeStatus, TaskStatus
from mo_api.models.execution_control import InterruptKind
from mo_api.models.repo import RepoDigest
from mo_api.storage.repositories import (
    EventRepository,
    PendingInterruptRepository,
    PlanRepository,
    TaskRepository,
)


async def test_generate_plan_returns_structured_plan(client, created_task_id) -> None:
    resp = await client.post(f"/api/tasks/{created_task_id}/plan")
    assert resp.status_code == 200
    body = resp.json()
    assert body["task_id"] == created_task_id
    assert body["confirmed_context"]
    assert body["proposed_steps"]
    assert body["report_rubric"]["weights"]
    assert body["risk_summary"]

    task = await client.get(f"/api/tasks/{created_task_id}")
    assert task.json()["status"] == "WAITING_USER_CLARIFICATION"


async def test_get_latest_plan(client, created_task_id) -> None:
    await client.post(f"/api/tasks/{created_task_id}/plan")
    resp = await client.get(f"/api/tasks/{created_task_id}/plan")
    assert resp.status_code == 200
    assert resp.json()["task_id"] == created_task_id


async def test_clarifications_then_approval(client, created_task_id) -> None:
    await client.post(f"/api/tasks/{created_task_id}/plan")
    clar = await client.post(
        f"/api/tasks/{created_task_id}/clarifications",
        json={"answers": [{"question_id": "comparison_focus", "answer": "可复现性"}]},
    )
    assert clar.status_code == 200
    assert any(c.startswith("对比重点: 可复现性") for c in clar.json()["confirmed_context"])

    task = await client.get(f"/api/tasks/{created_task_id}")
    assert task.json()["status"] == "WAITING_USER_APPROVAL"

    approve = await client.post(
        f"/api/tasks/{created_task_id}/approve-plan",
        json={},
    )
    assert approve.status_code == 200
    assert approve.json()["status"] == "PLAN_APPROVED"


async def test_plan_api_rejects_a_stale_review_id_and_accepts_the_current_one(client, created_task_id) -> None:
    await client.post(f"/api/tasks/{created_task_id}/plan")
    clar = await client.post(f"/api/tasks/{created_task_id}/clarifications", json={"answers": [{"question_id": "comparison_focus", "answer": "可复现性"}]})
    plan_id = clar.json()["id"]
    rejected = await client.post(f"/api/tasks/{created_task_id}/approve-plan", json={"expected_plan_id": "superseded-plan"})
    assert rejected.status_code == 409
    assert "计划版本已变化" in rejected.json()["detail"]
    assert (await client.get(f"/api/tasks/{created_task_id}")).json()["status"] == "WAITING_USER_APPROVAL"
    accepted = await client.post(f"/api/tasks/{created_task_id}/approve-plan", json={"expected_plan_id": plan_id})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["plan"]["id"] == plan_id
    assert (await client.get(f"/api/tasks/{created_task_id}")).json()["status"] == "PLAN_APPROVED"


async def test_invalid_clarification_question_keeps_waiting_for_clarification(
    client, created_task_id
) -> None:
    await client.post(f"/api/tasks/{created_task_id}/plan")

    clar = await client.post(
        f"/api/tasks/{created_task_id}/clarifications",
        json={"answers": [{"question_id": "typo_focus", "answer": "可复现性"}]},
    )
    assert clar.status_code == 409
    assert "unknown clarification question_id" in clar.json()["detail"]

    task = await client.get(f"/api/tasks/{created_task_id}")
    assert task.json()["status"] == "WAITING_USER_CLARIFICATION"


async def test_approve_without_plan_returns_409(client, created_task_id) -> None:
    resp = await client.post(
        f"/api/tasks/{created_task_id}/approve-plan",
        json={},
    )
    assert resp.status_code == 409


async def test_report_writer_cannot_be_disabled(client, created_task_id) -> None:
    await client.post(f"/api/tasks/{created_task_id}/plan")
    await client.post(
        f"/api/tasks/{created_task_id}/clarifications",
        json={
            "answers": [
                {"question_id": "comparison_focus", "answer": "研究价值"}
            ]
        },
    )
    latest = await client.get(f"/api/tasks/{created_task_id}/plan")
    report_step = next(
        step
        for step in latest.json()["proposed_steps"]
        if step["node_id"] == "report_writer"
    )

    rejected = await client.post(
        f"/api/tasks/{created_task_id}/approve-plan",
        json={"disabled_step_ids": [report_step["id"]]},
    )
    assert rejected.status_code == 409

    task = await client.get(f"/api/tasks/{created_task_id}")
    assert task.json()["status"] == TaskStatus.WAITING_USER_APPROVAL.value

    approved = await client.post(
        f"/api/tasks/{created_task_id}/approve-plan",
        json={},
    )
    assert approved.status_code == 200


async def test_legacy_plan_cannot_reenable_report_writer_editing(
    client, created_task_id, engine
) -> None:
    await client.post(f"/api/tasks/{created_task_id}/plan")
    await client.post(
        f"/api/tasks/{created_task_id}/clarifications",
        json={
            "answers": [
                {"question_id": "comparison_focus", "answer": "研究价值"}
            ]
        },
    )
    with Session(engine) as session:
        row = PlanRepository(session).get_latest_row(created_task_id)
        assert row is not None
        plan_data = dict(row.plan_data)
        steps = [dict(step) for step in plan_data["proposed_steps"]]
        report_step = next(
            step for step in steps if step["node_id"] == "report_writer"
        )
        report_step["user_editable"] = True
        plan_data["proposed_steps"] = steps
        row.plan_data = plan_data
        session.add(row)
        session.commit()

    rejected = await client.post(
        f"/api/tasks/{created_task_id}/approve-plan",
        json={"disabled_step_ids": [report_step["id"]]},
    )
    assert rejected.status_code == 409


async def test_replan_creates_new_plan(client, created_task_id) -> None:
    await client.post(f"/api/tasks/{created_task_id}/plan")
    await client.post(
        f"/api/tasks/{created_task_id}/clarifications",
        json={"answers": [{"question_id": "comparison_focus", "answer": "工程成熟度"}]},
    )
    await client.post(f"/api/tasks/{created_task_id}/approve-plan", json={})

    replan = await client.post(
        f"/api/tasks/{created_task_id}/replan",
        json={"reason": "证据冲突"},
    )
    assert replan.status_code == 200

    task = await client.get(f"/api/tasks/{created_task_id}")
    assert task.json()["status"] in {"WAITING_USER_CLARIFICATION", "WAITING_USER_APPROVAL"}


async def test_executing_replan_pauses_and_resumes_from_checkpoint(
    client, engine, monkeypatch
) -> None:
    created = await client.post(
        "/api/tasks",
        json={
            "goal": "分析一个仓库的研究价值",
            "repo_urls": ["https://github.com/owner/repo-a"],
            "permissions": {"allow_repo_clone": True},
        },
    )
    task_id = created.json()["task_id"]
    plan = await client.post(f"/api/tasks/{task_id}/plan")
    assert plan.status_code == 200
    approved = await client.post(f"/api/tasks/{task_id}/approve-plan", json={})
    assert approved.status_code == 200
    assert approved.json()["status"] == TaskStatus.PLAN_APPROVED.value

    node_started = asyncio.Event()
    allow_node_finish = asyncio.Event()

    async def gated_ingest(self, repo_url: str, *, token: str | None = None):
        node_started.set()
        await allow_node_finish.wait()
        return RepoDigest(
            summary="summary",
            tree="README.md",
            content={"README.md": "# demo"},
            source_uri=repo_url,
        )

    monkeypatch.setattr(GitingestAdapter, "ingest", gated_ingest)
    execute = await client.post(f"/api/tasks/{task_id}/execute")
    assert execute.status_code == 200
    await asyncio.wait_for(node_started.wait(), timeout=2)

    replan_request = asyncio.create_task(
        client.post(
            f"/api/tasks/{task_id}/replan",
            json={"reason": "evidence conflict"},
        )
    )
    await asyncio.sleep(0)
    allow_node_finish.set()
    replan = await asyncio.wait_for(replan_request, timeout=5)

    assert replan.status_code == 200
    task = (await client.get(f"/api/tasks/{task_id}")).json()
    assert task["status"] == TaskStatus.WAITING_USER_APPROVAL.value
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).get_active(task_id)
        assert pending is not None
        assert pending.kind is InterruptKind.REPLAN

    reapproved = await client.post(f"/api/tasks/{task_id}/approve-plan", json={"expected_plan_id": replan.json()["id"]})
    assert reapproved.status_code == 200, reapproved.text
    assert reapproved.json()["status"] == TaskStatus.PLAN_APPROVED.value
    approved_task = (await client.get(f"/api/tasks/{task_id}")).json()
    context = approved_task["execution_context"]
    started = await client.post(
        f"/api/tasks/{task_id}/execute",
        json={
            "idempotency_key": "replan-execute-0001",
            "expected_plan_version": context["expected_plan_version"],
            "interrupt_id": context["interrupt_id"],
            "expected_input_fingerprint": context["expected_input_fingerprint"],
        },
    )
    assert started.status_code == 200, started.text
    assert started.json()["status"] == TaskStatus.EXECUTING.value

    for _ in range(80):
        await asyncio.sleep(0.1)
        with Session(engine) as session:
            current = TaskRepository(session).get(task_id)
            if current is not None and current.status is TaskStatus.REPORT_DRAFT:
                break
    else:
        pytest.fail("replanned task did not resume to REPORT_DRAFT")

    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
        completed_repo_ingest = [
            event
            for event in events
            if event.node == "repo_ingest"
            and event.status is NodeStatus.COMPLETED
        ]
        assert len(completed_repo_ingest) == 1
        assert PendingInterruptRepository(session).get_active(task_id) is None


async def test_unknown_answer_falls_back_to_default(client, created_task_id) -> None:
    """不知道 → 采用默认值: an empty submission never blocks; the default is an assumption."""
    await client.post(f"/api/tasks/{created_task_id}/plan")
    clar = await client.post(f"/api/tasks/{created_task_id}/clarifications", json={"answers": []})
    assert clar.status_code == 200
    body = clar.json()
    assert body["research_directives"]["comparison_focus"] == "综合对比"
    assert any("对比重点: 综合对比（默认值" in a for a in body["assumptions"])
    task = await client.get(f"/api/tasks/{created_task_id}")
    assert task.json()["status"] == "WAITING_USER_APPROVAL"


async def test_paper_only_task_plans_without_repositories(client) -> None:
    created = await client.post(
        "/api/tasks",
        json={
            "goal": "综述扩散模型少步采样方法",
            "research_mode": "paper_only",
            "paper_urls": ["https://arxiv.org/abs/2206.00927"],
            "research_contract": {"research_question": "10 步内哪种采样器 FID 最好？"},
        },
    )
    assert created.status_code in (200, 201), created.text
    task_id = created.json()["task_id"]
    assert (await client.get(f"/api/tasks/{task_id}")).json()["research_mode"] == "paper_only"
    plan = await client.post(f"/api/tasks/{task_id}/plan")
    assert plan.status_code == 200
    body = plan.json()
    assert body["research_mode"] == "paper_only"
    assert body["repo_candidates"] == []
    assert "repo_ingest" not in [s["node_id"] for s in body["proposed_steps"]]
    assert body["research_directives"]["research_question"].startswith("10 步内")
    task = await client.get(f"/api/tasks/{task_id}")
    assert task.json()["status"] == "WAITING_USER_APPROVAL"
