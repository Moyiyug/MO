"""SSE streams must not hold a database connection after the task check."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel

from mo_api.models.enums import NodeStatus
from mo_api.models.events import NodeEvent
from mo_api.routers import events
from mo_api.services.event_bus import EventBus
from mo_api.storage.db import get_session
from mo_api.storage.repositories import PendingInterruptRepository, TaskRepository
from mo_api.storage.tables import TaskTable


class Connection:
    def __init__(self, app: FastAPI, path: str) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()
        self.queue.put_nowait(
            {"type": "http.request", "body": b"", "more_body": False}
        )
        self.started = asyncio.Event()
        self.status: int | None = None
        self.body = b""
        self.error: str | None = None
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": [],
            "server": ("probe", 80),
            "client": ("probe", 1000),
            "root_path": "",
        }

        async def send(message):
            if message["type"] == "http.response.start":
                self.status = message["status"]
                self.started.set()
            elif message["type"] == "http.response.body":
                self.body += message.get("body") or b""

        async def run() -> None:
            try:
                await app(scope, self.queue.get, send)
            except Exception as exc:
                self.error = type(exc).__name__
                self.started.set()

        self.task = asyncio.create_task(run())

    async def close(self) -> None:
        self.queue.put_nowait({"type": "http.disconnect"})
        try:
            await asyncio.wait_for(self.task, 1)
        except asyncio.TimeoutError:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)


def _app(tmp_path: Path, bus: EventBus):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'sse.db'}",
        connect_args={"check_same_thread": False},
        pool_size=2,
        max_overflow=0,
        pool_timeout=0.15,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(TaskTable(id="probe", goal="sse lifecycle", status="EXECUTING"))
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/tasks/{task_id}")
    def read_task(task_id: str, session: Session = Depends(get_session)):
        task = TaskRepository(session).get(task_id)
        return {"id": None if task is None else task.task_id}

    @app.get("/api/tasks/{task_id}/approval")
    def read_approval(task_id: str, session: Session = Depends(get_session)):
        pending = PendingInterruptRepository(session).get_active(task_id)
        return {"status": None if pending is None else pending.status.value}

    app.include_router(events.router)
    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[events.get_bus] = lambda: bus
    return app, engine


async def _open(app: FastAPI, path: str = "/api/tasks/probe/events") -> Connection:
    connection = Connection(app, path)
    await asyncio.wait_for(connection.started.wait(), 2)
    return connection


@pytest.mark.asyncio
async def test_idle_streams_release_connections_and_task_reads_still_work(tmp_path):
    app, engine = _app(tmp_path, EventBus())
    streams = [await _open(app) for _ in range(2)]
    await asyncio.sleep(0.05)
    assert engine.pool.checkedout() == 0
    assert all(item.status == 200 for item in streams)
    detail = await _open(app, "/api/tasks/probe")
    await asyncio.wait_for(detail.task, 1)
    assert detail.status == 200
    assert engine.pool.checkedout() == 0
    for item in streams:
        await item.close()
    assert engine.pool.checkedout() == 0
    engine.dispose()


@pytest.mark.asyncio
async def test_missing_task_is_404_before_the_stream(tmp_path):
    app, engine = _app(tmp_path, EventBus())
    missing = await _open(app, "/api/tasks/missing/events")
    assert missing.status == 404
    assert b"QueuePool" not in missing.body
    await missing.close()
    engine.dispose()


@pytest.mark.asyncio
async def test_pool_timeout_is_retryable_and_does_not_block_the_loop(tmp_path):
    app, engine = _app(tmp_path, EventBus())
    holds = [engine.connect(), engine.connect()]
    started = time.perf_counter()

    async def pulse() -> float:
        await asyncio.sleep(0.02)
        return (time.perf_counter() - started) * 1000

    probe = asyncio.create_task(pulse())
    extra = Connection(app, "/api/tasks/probe/events")
    await asyncio.wait_for(extra.started.wait(), 2)
    elapsed = await probe
    assert extra.status == 503
    assert b"event_service_busy" in extra.body
    assert b"QueuePool" not in extra.body
    assert b"sqlite" not in extra.body.lower()
    assert elapsed < 80
    for hold in holds:
        hold.close()
    await extra.close()
    engine.dispose()


@pytest.mark.asyncio
async def test_disconnect_releases_the_subscription(tmp_path):
    bus = EventBus()
    app, engine = _app(tmp_path, bus)
    streams = [await _open(app) for _ in range(2)]
    for item in streams:
        await item.close()
    assert engine.pool.checkedout() == 0
    assert sum(len(queues) for queues in bus._subscribers.values()) == 0
    engine.dispose()


@pytest.mark.asyncio
async def test_twenty_idle_streams_and_repeated_cycles_return_to_zero(tmp_path):
    bus = EventBus()
    app, engine = _app(tmp_path, bus)
    streams = [await _open(app) for _ in range(20)]
    await asyncio.sleep(0.05)
    assert engine.pool.checkedout() == 0
    for item in streams:
        await item.close()
    for _ in range(100):
        item = await _open(app)
        await item.close()
    assert engine.pool.checkedout() == 0
    assert sum(len(queues) for queues in bus._subscribers.values()) == 0
    engine.dispose()


@pytest.mark.asyncio
async def test_real_bus_keeps_health_responsive_while_streams_stay_open(tmp_path, monkeypatch):
    bus = EventBus()
    app, engine = _app(tmp_path, bus)
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    streams = [await _open(app) for _ in range(20)]

    async def slow_work() -> None:
        await asyncio.to_thread(time.sleep, 30)

    worker = asyncio.create_task(slow_work())
    samples: list[float] = []
    for path in ("/health", "/api/tasks/probe", "/api/tasks/probe/approval"):
        for _ in range(8):
            started = time.perf_counter()
            response = await _open(app, path)
            samples.append((time.perf_counter() - started) * 1000)
            assert response.status == 200
            await asyncio.wait_for(response.task, 1)
    assert len(samples) == 24
    await worker
    ordered = sorted(samples)
    p95 = ordered[max(int(len(ordered) * 0.95) - 1, 0)]
    assert p95 < 500
    assert max(samples) < 2000
    event = NodeEvent(
        task_id="probe",
        seq=0,
        node="repo_ingest",
        status=NodeStatus.RUNNING,
        evidence_ids=[],
        logs=["index still running"],
        created_at=datetime(2026, 9, 24, tzinfo=timezone.utc),
    )
    saved = await bus.publish(event)
    assert saved.seq == 1
    again = await _open(app)
    await asyncio.sleep(0.1)
    assert b'"seq": 1' in again.body or b'"seq":1' in again.body
    await again.close()
    for item in streams:
        await item.close()
    assert engine.pool.checkedout() == 0
    engine.dispose()


@pytest.mark.asyncio
async def test_cancelled_stream_releases_its_subscription(tmp_path):
    bus = EventBus()
    app, engine = _app(tmp_path, bus)
    stream = await _open(app)
    stream.task.cancel()
    await asyncio.gather(stream.task, return_exceptions=True)
    assert sum(len(queues) for queues in bus._subscribers.values()) == 0
    assert engine.pool.checkedout() == 0
    engine.dispose()


@pytest.mark.asyncio
async def test_history_failure_unsubscribes(monkeypatch, tmp_path):
    bus = EventBus()
    _app(tmp_path, bus)

    def fail_history(task_id: str, since_seq: int) -> list[NodeEvent]:
        raise RuntimeError("history failed")

    monkeypatch.setattr(bus, "list_since", fail_history)
    with pytest.raises(RuntimeError, match="history failed"):
        async for _item in events._event_stream("probe", 0, bus):
            pass
    assert sum(len(queues) for queues in bus._subscribers.values()) == 0


@pytest.mark.asyncio
async def test_replay_and_live_events_stay_monotonic(monkeypatch, tmp_path):
    bus = EventBus()
    _app_unused, engine = _app(tmp_path, bus)
    del _app_unused
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    first = NodeEvent(
        task_id="probe",
        seq=0,
        node="repo_ingest",
        status=NodeStatus.COMPLETED,
        evidence_ids=[],
        logs=["first repository published"],
        created_at=datetime(2026, 9, 24, tzinfo=timezone.utc),
    )
    await bus.publish(first)

    stream = events._event_stream("probe", 0, bus)
    seqs: list[int] = []
    try:
        while len(seqs) < 1:
            item = await anext(stream)
            if item["event"] == "node":
                seqs.append(int(item["data"].split('"seq":')[1].split(",")[0]))
        second = first.model_copy(update={"logs": ["second repository waiting"]})
        await bus.publish(second)
        while len(seqs) < 2:
            item = await anext(stream)
            if item["event"] == "node":
                seqs.append(int(item["data"].split('"seq":')[1].split(",")[0]))
    finally:
        await stream.aclose()
    assert seqs == [1, 2]
    assert sum(len(queues) for queues in bus._subscribers.values()) == 0
    engine.dispose()
