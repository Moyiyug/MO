"""Offline smoke driver. The injected client is the API."""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mo_api.services.smoke_session import SmokeSession

KERAS = "https://github.com/keras-team/keras"
DETECTRON = "https://github.com/facebookresearch/detectron2"
CVNETS = "https://github.com/apple-aiml-research/ml-cvnets"
REPOS = [KERAS, DETECTRON, CVNETS]
START = datetime(2026, 9, 28, tzinfo=timezone.utc)


def _driver():
    path = Path(__file__).resolve().parents[5] / "scripts" / "smoke_live_image_framework.py"
    spec = importlib.util.spec_from_file_location("smoke_live_image_framework", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Response:
    def __init__(self, status: int, payload: object) -> None:
        self.status_code = status
        self._payload = payload

    def json(self) -> object:
        return self._payload


class _RecordingClient:
    def __init__(self, routes: dict[tuple[str, str], tuple[int, object]]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str]] = []

    async def get(self, url: str, **kwargs: object) -> _Response:
        return self._hit("GET", url)

    async def post(self, url: str, **kwargs: object) -> _Response:
        return self._hit("POST", url)

    def _hit(self, method: str, url: str) -> _Response:
        path = url.split("?", 1)[0]
        if not path.startswith("/"):
            path = "/" + path.split("/", 3)[-1]
        self.calls.append((method, path))
        for (route_method, suffix), (status, payload) in self.routes.items():
            if method == route_method and path.endswith(suffix):
                return _Response(status, payload)
        return _Response(404, {})


def _clock():
    return START


def _grant(module, **overrides: object):
    values = {
        "create": True,
        "execute": True,
        "confirm": True,
        "export": False,
        "recovery_categories": (),
        "logical_budget": 128,
        "transport_budget": 1024,
        "time_budget": timedelta(minutes=120),
    }
    values.update(overrides)
    return module.SmokeAuthorization(**values)


def _routes(task_id: str = "task-1") -> dict[tuple[str, str], tuple[int, object]]:
    cards = [
        {"id": "card-keras", "task_id": task_id, "repo_url": KERAS, "repo_name": "keras", "summary": "k"},
        {"id": "card-detectron2", "task_id": task_id, "repo_url": DETECTRON, "repo_name": "detectron2", "summary": "d"},
        {"id": "card-cvnets", "task_id": task_id, "repo_url": CVNETS, "repo_name": "cvnets", "summary": "c"},
    ]
    return {
        ("POST", "/api/tasks"): (201, {"task_id": task_id, "status": "PLANNING"}),
        ("POST", f"/api/tasks/{task_id}/plan"): (200, {"proposed_steps": [{"id": "s1", "node_id": "repo_ingest"}]}),
        ("GET", f"/api/tasks/{task_id}/repo-candidates"): (200, {"candidates": [{"repo_url": url} for url in REPOS]}),
        ("POST", f"/api/tasks/{task_id}/repo-candidates"): (200, {"candidates": [{"repo_url": url} for url in REPOS]}),
        ("POST", f"/api/tasks/{task_id}/approve-plan"): (200, {"status": "PLAN_APPROVED"}),
        ("POST", f"/api/tasks/{task_id}/execute"): (200, {"status": "EXECUTING"}),
        ("GET", f"/api/tasks/{task_id}"): (
            200,
            {
                "task_id": task_id,
                "status": "REPORT_DRAFT",
                "repo_urls": list(REPOS),
                "execution_context": {"expected_input_fingerprint": "sha256:input"},
            },
        ),
        ("GET", f"/api/tasks/{task_id}/repos"): (200, cards),
        ("GET", f"/api/tasks/{task_id}/comparison"): (200, {"repo_urls": list(REPOS)}),
        ("GET", f"/api/tasks/{task_id}/report/versions"): (200, [{"id": "snap-1", "version": 1}]),
        ("GET", f"/api/tasks/{task_id}/report/versions/1"): (
            200,
            {"reader_ready": True, "provenance": {"source_fingerprint": "sha256:input"}},
        ),
        ("GET", f"/api/tasks/{task_id}/evidence"): (200, [{"id": "ev-1"}]),
        ("GET", f"/api/tasks/{task_id}/report/progress"): (200, {"status": "ready"}),
        ("GET", f"/api/tasks/{task_id}/report/quality"): (200, {"blocking_issue_codes": []}),
    }


@pytest.mark.asyncio
async def test_unapproved_driver_makes_no_api_call(tmp_path) -> None:
    module = _driver()
    client = _RecordingClient(_routes())
    result = await module.run_smoke_driver(
        client=client,
        root=tmp_path,
        clock=_clock,
        authorization=None,
    )
    assert result.exit_code == 2
    assert result.api_calls == 0
    assert client.calls == []


@pytest.mark.asyncio
async def test_authorized_driver_reads_api_payloads_and_passes_generation(tmp_path) -> None:
    module = _driver()
    client = _RecordingClient(_routes())
    result = await module.run_smoke_driver(
        client=client,
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-1",
    )
    paths = [path for _method, path in client.calls]
    assert ("POST", "/api/tasks") in client.calls
    assert any(path.endswith("/approve-plan") for path in paths)
    approve_at = paths.index(next(path for path in paths if path.endswith("/approve-plan")))
    execute_at = paths.index(next(path for path in paths if path.endswith("/execute")))
    assert approve_at < execute_at
    assert any(path.endswith("/repo-candidates") for path in paths)
    assert result.exit_code == 0
    assert result.api_calls == len(client.calls)
    assert result.api_calls > 0
    assert result.session.session_id == "smoke-1"
    assert result.session.generation_passed is True
    assert result.session.review_export_passed is False
    resumed_client = _RecordingClient(_routes())
    resumed = await module.run_smoke_driver(
        client=resumed_client,
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-1",
    )
    assert resumed.session.session_id == result.session.session_id


@pytest.mark.asyncio
async def test_real_client_create_plan_approve_execute(client, tmp_path) -> None:
    module = _driver()
    result = await module.run_smoke_driver(
        client=client,
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-real",
    )
    assert result.api_calls > 0
    assert result.exit_code in {0, 3}


@pytest.mark.asyncio
async def test_same_error_does_not_refresh_no_progress_timer(tmp_path) -> None:
    module = _driver()
    routes = _routes()
    routes[("GET", "/api/tasks/task-1")] = (200, {"task_id": "task-1", "status": "EXECUTING", "repo_urls": list(REPOS), "error": "same-boom"})
    routes[("GET", "/api/tasks/task-1/report/versions")] = (200, [])
    first = await module.run_smoke_driver(
        client=_RecordingClient(routes),
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-err",
    )
    marked = first.session.state.last_substantive_at
    second = await module.run_smoke_driver(
        client=_RecordingClient(routes),
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-err",
    )
    assert second.session.state.last_substantive_at == marked


@pytest.mark.asyncio
async def test_budget_exhaustion_stops_and_keeps_the_session(tmp_path) -> None:
    module = _driver()
    ticks = {"n": 0}

    def clock():
        ticks["n"] += 1
        if ticks["n"] > 4:
            return START + timedelta(minutes=121)
        return START

    result = await module.run_smoke_driver(
        client=_RecordingClient(_routes()),
        root=tmp_path,
        clock=clock,
        authorization=_grant(module, time_budget=timedelta(minutes=120)),
        session_id="smoke-budget",
    )
    assert result.exit_code == 3
    stored = json.loads((tmp_path / "smoke-budget" / "session.json").read_text(encoding="utf-8"))
    assert stored["session_id"] == "smoke-budget"
    assert stored["task_seconds_used"] > 0
    assert (tmp_path / "smoke-budget" / "session.json").is_file()


@pytest.mark.asyncio
async def test_damaged_log_pauses_without_clearing_budget(tmp_path) -> None:
    now = lambda: START
    session = SmokeSession.open(tmp_path, "smoke-hurt", clock=now, task_id="task-1")
    session.record_recovery("interrupt-1")
    session.record_transport()
    path = tmp_path / "smoke-hurt" / "events.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[0] = "{not-json"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    before = json.loads((tmp_path / "smoke-hurt" / "session.json").read_text(encoding="utf-8"))
    module = _driver()
    result = await module.run_smoke_driver(
        client=_RecordingClient(_routes()),
        root=tmp_path,
        clock=now,
        authorization=_grant(module),
        session_id="smoke-hurt",
    )
    after = json.loads((tmp_path / "smoke-hurt" / "session.json").read_text(encoding="utf-8"))
    assert result.exit_code == 4
    assert result.api_calls == 0
    assert after["recovery_count"] == before["recovery_count"] == 1
    assert after["transport_count"] == 1
