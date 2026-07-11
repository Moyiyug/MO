"""Durable report-generation operation tests (F-019/R-004)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlmodel import Session

from mo_api.models.report_operation import ReportGenerationStatus
from mo_api.storage.repositories import (
    ReportGenerationConflict,
    ReportGenerationOperationRepository,
)


def test_report_generation_operation_is_idempotent_after_completion(engine) -> None:
    with Session(engine) as session:
        repo = ReportGenerationOperationRepository(session)
        claimed = repo.claim("task-1", "task-1:workflow:v2", "owner-a")
        assert claimed.status is ReportGenerationStatus.RUNNING

        completed = repo.complete(
            "task-1:workflow:v2",
            "owner-a",
            report_id="report-1",
        )
        assert completed.status is ReportGenerationStatus.COMPLETED

        cached = repo.claim("task-1", "task-1:workflow:v2", "owner-b")
        assert cached.status is ReportGenerationStatus.COMPLETED
        assert cached.report_id == "report-1"


def test_report_generation_operation_blocks_ambiguous_automatic_retry(engine) -> None:
    with Session(engine) as session:
        repo = ReportGenerationOperationRepository(session)
        repo.claim("task-1", "task-1:workflow:v2", "previous-process")

    with Session(engine) as session:
        with pytest.raises(ReportGenerationConflict, match="manual recovery"):
            ReportGenerationOperationRepository(session).claim(
                "task-1",
                "task-1:workflow:v2",
                "new-process",
            )


def test_report_generation_operation_has_one_concurrent_owner(engine) -> None:
    barrier = Barrier(2)

    def claim(owner_id: str) -> str:
        with Session(engine) as session:
            barrier.wait()
            try:
                ReportGenerationOperationRepository(session).claim(
                    "task-race",
                    "task-race:workflow:v2",
                    owner_id,
                )
                return "won"
            except ReportGenerationConflict:
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, ["owner-a", "owner-b"]))

    assert sorted(results) == ["conflict", "won"]
