"""Durable execution-control repository tests (F-003/F-010)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlmodel import Session

from mo_api.models.execution_control import InterruptKind, InterruptStatus
from mo_api.storage.repositories import (
    ExecutionLeaseConflict,
    ExecutionLeaseRepository,
    PendingInterruptConflict,
    PendingInterruptRepository,
)
from mo_api.storage.tables import TaskTable


@dataclass
class MutableClock:
    value: datetime

    def now(self) -> datetime:
        return self.value

    def advance(self, *, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


def test_execution_lease_rejects_another_owner_before_expiry(engine) -> None:
    clock = MutableClock(datetime(2026, 7, 10, tzinfo=timezone.utc))
    with Session(engine) as session:
        repo = ExecutionLeaseRepository(session, now=clock.now)
        repo.acquire("task-1", "owner-a", ttl_seconds=30)

        with pytest.raises(ExecutionLeaseConflict):
            repo.acquire("task-1", "owner-b", ttl_seconds=30)


def test_execution_lease_can_be_reclaimed_after_expiry(engine) -> None:
    clock = MutableClock(datetime(2026, 7, 10, tzinfo=timezone.utc))
    with Session(engine) as session:
        repo = ExecutionLeaseRepository(session, now=clock.now)
        first = repo.acquire("task-1", "owner-a", ttl_seconds=1)
        assert first.owner_id == "owner-a"

        clock.advance(seconds=2)
        second = repo.acquire("task-1", "owner-b", ttl_seconds=30)

        assert second.owner_id == "owner-b"
        assert second.acquired_at == clock.now()


def test_same_owner_renews_execution_lease(engine) -> None:
    clock = MutableClock(datetime(2026, 7, 10, tzinfo=timezone.utc))
    with Session(engine) as session:
        repo = ExecutionLeaseRepository(session, now=clock.now)
        first = repo.acquire("task-1", "owner-a", ttl_seconds=30)
        clock.advance(seconds=5)

        renewed = repo.acquire("task-1", "owner-a", ttl_seconds=30)

        assert renewed.acquired_at == first.acquired_at
        assert renewed.heartbeat_at == clock.now()
        assert renewed.expires_at == clock.now() + timedelta(seconds=30)


def test_startup_reclaim_does_not_steal_unexpired_lease(engine) -> None:
    clock = MutableClock(datetime(2026, 7, 10, tzinfo=timezone.utc))
    with Session(engine) as session:
        repo = ExecutionLeaseRepository(session, now=clock.now)
        repo.acquire("task-1", "owner-a", ttl_seconds=30)

        with pytest.raises(ExecutionLeaseConflict):
            repo.reclaim_orphaned("task-1", "owner-b", ttl_seconds=30)


def test_execution_lease_compare_and_swap_has_one_concurrent_winner(engine) -> None:
    barrier = Barrier(2)

    def contend(owner_id: str) -> str:
        with Session(engine) as session:
            barrier.wait()
            try:
                ExecutionLeaseRepository(session).acquire(
                    "task-race",
                    owner_id,
                    ttl_seconds=30,
                )
                return "won"
            except ExecutionLeaseConflict:
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(contend, ["owner-a", "owner-b"]))

    assert sorted(results) == ["conflict", "won"]


def test_pending_interrupt_request_and_resolve_are_idempotent(engine) -> None:
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        first = repo.request(
            task_id="task-1",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="repository clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key="task-1:repo_ingest:1",
        )
        again = repo.request(
            task_id="task-1",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="repository clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key="task-1:repo_ingest:1",
        )

        assert again.id == first.id
        waiting = repo.mark_waiting(first.id)
        assert waiting.status is InterruptStatus.WAITING_USER
        assert repo.get_active("task-1").id == first.id

        resume_pending = repo.mark_resume_pending(first.id)
        assert resume_pending.status is InterruptStatus.RESUME_PENDING

        resolved = repo.resolve("task-1", first.idempotency_key)
        resolved_again = repo.resolve("task-1", first.idempotency_key)

        assert resolved.resolved_at is not None
        assert resolved_again.id == first.id
        assert repo.get_active("task-1") is None


def test_handoff_replaces_resume_pending_without_two_active_rows(engine) -> None:
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        old = repo.request(
            task_id="task-handoff",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="MODEL_RESPONSE_INVALID",
            required_action="明确批准后才允许新的一次调用",
            risk="medium",
            idempotency_key="task-handoff:repo_ingest:ckpt-a:step_approval:https://github.com/ultralytics/ultralytics",
            status=InterruptStatus.RESUME_PENDING,
        )
        created = repo.handoff_resumed(
            old_id=old.id,
            task_id="task-handoff",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="INDEX_EXPANSION_APPROVAL_REQUIRED",
            required_action="批准后才继续该仓库的未完成阶段",
            risk="medium",
            idempotency_key="task-handoff:repo_ingest:ckpt-b:step_approval:https://github.com/huggingface/pytorch-image-models",
        )
        again = repo.handoff_resumed(
            old_id=old.id,
            task_id="task-handoff",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="INDEX_EXPANSION_APPROVAL_REQUIRED",
            required_action="批准后才继续该仓库的未完成阶段",
            risk="medium",
            idempotency_key="task-handoff:repo_ingest:ckpt-b:step_approval:https://github.com/huggingface/pytorch-image-models",
        )
    assert created.id == again.id
    assert created.status is InterruptStatus.WAITING_USER
    assert created.reason == "INDEX_EXPANSION_APPROVAL_REQUIRED"
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        active = repo.get_active("task-handoff")
        assert active is not None
        assert active.id == created.id
        previous = repo.get_by_id(old.id)
        assert previous is not None
        assert previous.status is InterruptStatus.RESOLVED


def test_handoff_rejects_a_resolved_row_without_creating_another(engine) -> None:
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        old = repo.request(
            task_id="task-closed",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="MODEL_RESPONSE_INVALID",
            required_action="wait",
            risk="medium",
            idempotency_key="task-closed:old",
            status=InterruptStatus.RESUME_PENDING,
        )
        repo.resolve("task-closed", old.idempotency_key)
        with pytest.raises(PendingInterruptConflict):
            repo.handoff_resumed(
                old_id=old.id,
                task_id="task-closed",
                node="repo_ingest",
                kind=InterruptKind.STEP_APPROVAL,
                reason="INDEX_EXPANSION_APPROVAL_REQUIRED",
                required_action="wait",
                risk="medium",
                idempotency_key="task-closed:new",
            )
    with Session(engine) as session:
        assert PendingInterruptRepository(session).get_active("task-closed") is None


def test_handoff_commit_failure_keeps_the_old_approval(engine) -> None:
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        old = repo.request(
            task_id="task-rollback",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="MODEL_RESPONSE_INVALID",
            required_action="wait",
            risk="medium",
            idempotency_key="task-rollback:old",
            status=InterruptStatus.RESUME_PENDING,
        )

        def fail_commit() -> None:
            raise RuntimeError("commit failed")

        session.commit = fail_commit  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="commit failed"):
            repo.handoff_resumed(
                old_id=old.id,
                task_id="task-rollback",
                node="repo_ingest",
                kind=InterruptKind.STEP_APPROVAL,
                reason="INDEX_EXPANSION_APPROVAL_REQUIRED",
                required_action="wait",
                risk="medium",
                idempotency_key="task-rollback:new",
            )
        session.rollback()
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        active = repo.get_active("task-rollback")
        assert active is not None
        assert active.idempotency_key == "task-rollback:old"
        assert active.status is InterruptStatus.RESUME_PENDING


def test_step_approval_decision_has_single_winner(engine) -> None:
    with Session(engine) as session:
        session.add(
            TaskTable(
                id="task-decision",
                goal="test",
                repo_urls=["https://github.com/o/r"],
                paper_urls=[],
                status="EXECUTING",
                permissions={"allow_repo_clone": False},
            )
        )
        session.commit()
        repo = PendingInterruptRepository(session)
        pending = repo.request(
            task_id="task-decision",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="repository clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key="task-decision:repo_ingest:1",
            status=InterruptStatus.WAITING_USER,
        )

        rejected = repo.decide_step(pending.id, approved=False)
        assert rejected.status is InterruptStatus.RESOLVED
        assert session.get(TaskTable, "task-decision").status == "FAILED"

        with pytest.raises(PendingInterruptConflict):
            repo.decide_step(pending.id, approved=True)


def test_concurrent_step_approval_decisions_have_one_winner(engine) -> None:
    with Session(engine) as session:
        session.add(
            TaskTable(
                id="task-decision-race",
                goal="test",
                repo_urls=["https://github.com/o/r"],
                paper_urls=[],
                status="EXECUTING",
                permissions={"allow_repo_clone": False},
            )
        )
        session.commit()
        pending = PendingInterruptRepository(session).request(
            task_id="task-decision-race",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="repository clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key="task-decision-race:repo_ingest:1",
            status=InterruptStatus.WAITING_USER,
        )

    barrier = Barrier(2)

    def decide(approved: bool) -> str:
        with Session(engine) as session:
            barrier.wait()
            try:
                PendingInterruptRepository(session).decide_step(
                    pending.id,
                    approved=approved,
                )
                return "won"
            except PendingInterruptConflict:
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(decide, [True, False]))

    assert sorted(results) == ["conflict", "won"]
