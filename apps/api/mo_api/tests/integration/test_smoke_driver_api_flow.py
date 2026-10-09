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

    @property
    def text(self) -> str:
        return self._payload if isinstance(self._payload, str) else ""


class _RecordingClient:
    def __init__(self, routes: dict[tuple[str, str], tuple[int, object]]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str]] = []
        self.requests: list[tuple[str, str, object]] = []

    async def get(self, url: str, **kwargs: object) -> _Response:
        self.requests.append(("GET", url, None))
        return self._hit("GET", url)

    async def post(self, url: str, **kwargs: object) -> _Response:
        self.requests.append(("POST", url, kwargs.get("json")))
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
    references = [
        {"artifact_type": kind, "artifact_id": f"{kind}-1", "version": 1}
        for kind in ("research_brief", "research_landscape", "evidence_map", "method_assessment", "experiment_plan", "decision_memo")
    ]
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
        ("POST", f"/api/tasks/{task_id}/generate-report"): (200, {"task_id": task_id}),
        ("POST", f"/api/tasks/{task_id}/confirm-report"): (200, {"status": "DONE"}),
        ("POST", f"/api/tasks/{task_id}/export"): (200, "# Verified report\n"),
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
        ("GET", f"/api/tasks/{task_id}/artifacts"): (200, references),
        ("GET", f"/api/tasks/{task_id}/report/versions"): (200, [{"id": "snap-1", "version": 1}]),
        ("GET", f"/api/tasks/{task_id}/report/versions/1"): (
            200,
            {"reader_ready": True, "provenance": {"source_fingerprint": "sha256:input"}, "artifact_references": references},
        ),
        ("GET", f"/api/tasks/{task_id}/evidence"): (200, [{"id": "ev-1"}]),
        ("GET", f"/api/tasks/{task_id}/report/versions/1/evidence-index"): (200, {
            "task_id":task_id,"snapshot_id":"snap-1","report_version":1,
            "items":[{"evidence_id":"ev-1"}],"unresolved_references":[]}),
        ("GET", f"/api/tasks/{task_id}/report/progress"): (200, {"status": "ready"}),
        ("GET", f"/api/tasks/{task_id}/report/quality"): (200, {"blocking_issue_codes": []}),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize('broken',['empty','unresolved','foreign_snapshot','unavailable'])
async def test_smoke_checks_snapshot_evidence_index_even_when_task_evidence_exists(tmp_path,broken):
    module=_driver()
    routes=_routes()
    path='/api/tasks/task-1/report/versions/1/evidence-index'
    body=dict(routes[('GET',path)][1])
    if broken=='empty': body['items']=[]
    if broken=='unresolved': body['unresolved_references']=[{'evidence_id':'ev-2'}]
    if broken=='foreign_snapshot': body['snapshot_id']='other'
    routes[('GET',path)]=(404 if broken=='unavailable' else 200,body)
    client=_RecordingClient(routes)
    result=await module.run_smoke_driver(client=client,root=tmp_path,clock=_clock,
        authorization=_grant(module,export=True),session_id='broken-index')
    assert result.exit_code!=0 and not result.session.generation_passed
    assert not any(url.endswith('/confirm-report') or url.endswith('/export') for method,url in client.calls if method=='POST')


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
async def test_full_smoke_confirms_exact_version_and_saves_export(tmp_path) -> None:
    module = _driver()
    client = _RecordingClient(_routes())
    result = await module.run_smoke_driver(
        client=client, root=tmp_path, clock=_clock,
        authorization=_grant(module, export=True), session_id="full",
    )
    assert result.exit_code == 0
    assert result.session.review_export_passed is True
    confirmation = next(body for method, url, body in client.requests if url.endswith("/confirm-report"))
    assert confirmation == {"snapshot_version": 1}
    paths = [url for method, url in client.calls if method == "POST"]
    assert paths.index("/api/tasks/task-1/generate-report") < paths.index("/api/tasks/task-1/confirm-report")
    assert (tmp_path / "full" / "report.md").read_text(encoding="utf-8") == "# Verified report\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint,payload", [("confirm-report", {"detail": "stale"}), ("export", "")])
async def test_requested_closure_failure_is_not_a_green_smoke(tmp_path, endpoint, payload) -> None:
    module = _driver()
    routes = _routes()
    routes[("POST", f"/api/tasks/task-1/{endpoint}")] = (409, payload)
    result = await module.run_smoke_driver(
        client=_RecordingClient(routes), root=tmp_path, clock=_clock,
        authorization=_grant(module, export=True), session_id="blocked",
    )
    assert result.exit_code == 3
    assert result.session.generation_passed is True
    assert result.session.review_export_passed is False


@pytest.mark.asyncio
async def test_no_closure_grant_makes_no_confirmation_or_export_calls(tmp_path) -> None:
    module = _driver()
    client = _RecordingClient(_routes())
    result = await module.run_smoke_driver(
        client=client, root=tmp_path, clock=_clock,
        authorization=_grant(module, confirm=False, export=False), session_id="read",
    )
    assert result.exit_code == 0
    assert not any(url.endswith(("/confirm-report", "/export")) for _, url in client.calls)


@pytest.mark.asyncio
async def test_new_failure_does_not_multiply_the_recovery_budget_after_restart(tmp_path) -> None:
    module = _driver()
    session = SmokeSession.open(tmp_path, "spent", clock=_clock, task_id="task-1")
    session.record_recovery("previous-interrupt")
    routes = _routes()
    routes[("GET", "/api/tasks/task-1/report/progress")] = (200, _progress("next-interrupt"))
    client = _RecordingClient(routes)
    result = await module.run_smoke_driver(
        client=client, root=tmp_path, clock=_clock,
        authorization=_grant(module, recovery_categories=("report_recovery",)), session_id="spent",
    )
    assert result.exit_code == 3
    assert not any(url.endswith("/report/recovery") for _, url in client.calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("stale", [False, True])
async def test_recovered_report_checks_artifact_versions_not_approval_hash(tmp_path, stale) -> None:
    module = _driver()
    routes = _routes()
    routes[("GET", "/api/tasks/task-1")][1]["execution_context"] = {
        "interrupt_id": "consumed", "expected_input_fingerprint": "sha256:recovery-boundary",
    }
    if stale:
        current = [dict(row) for row in routes[("GET", "/api/tasks/task-1/artifacts")][1]]
        current[0].update(artifact_id="brief-2", version=2)
        routes[("GET", "/api/tasks/task-1/artifacts")] = (200, current)
    result = await module.run_smoke_driver(
        client=_RecordingClient(routes), root=tmp_path, clock=_clock,
        authorization=_grant(module), session_id="identity",
    )
    assert result.session.generation_passed is (not stale)
    assert result.exit_code == (3 if stale else 0)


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
    assert ("POST", "/api/tasks") not in resumed_client.calls
    assert not any(
        method == "POST" and path.endswith("/plan")
        for method, path in resumed_client.calls
    )
    assert not any(
        method == "POST" and path.endswith("/approve-plan")
        for method, path in resumed_client.calls
    )
    assert not any(
        method == "POST" and path.endswith("/execute")
        for method, path in resumed_client.calls
    )
    assert resumed.session.state.task_id == result.session.state.task_id == "task-1"
    stored = json.loads((tmp_path / "smoke-1" / "session.json").read_text(encoding="utf-8"))
    assert stored["task_id"] == "task-1"
    assert stored["create"] is True
    assert stored["execute"] is True
    assert stored["confirm"] is True
    assert stored["logical_budget"] == 128
    assert stored["transport_budget"] == 1024
    assert stored["approved_repo_urls"] == list(REPOS)


class _PathClient:
    def __init__(self, inner: object) -> None:
        self.inner = inner
        self.calls: list[tuple[str, str]] = []

    async def get(self, url: str, **kwargs: object) -> object:
        self.calls.append(("GET", str(url)))
        return await self.inner.get(url, **kwargs)

    async def post(self, url: str, **kwargs: object) -> object:
        self.calls.append(("POST", str(url)))
        return await self.inner.post(url, **kwargs)


@pytest.mark.asyncio
async def test_real_client_create_plan_approve_execute(client, tmp_path) -> None:
    module = _driver()
    logged = _PathClient(client)
    result = await module.run_smoke_driver(
        client=logged,
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-real",
    )
    paths = [url.split("?", 1)[0] for _method, url in logged.calls]
    assert any(path.endswith("/approve-plan") for path in paths)
    approve_at = paths.index(next(path for path in paths if path.endswith("/approve-plan")))
    execute_at = paths.index(next(path for path in paths if path.endswith("/execute")))
    assert approve_at < execute_at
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


class _DisconnectClient:
    def __init__(self, inner: _RecordingClient, failures: int) -> None:
        self.inner = inner
        self.failures = failures
        self.attempts = 0

    async def get(self, url: str, **kwargs: object) -> object:
        return await self.inner.get(url, **kwargs)

    async def post(self, url: str, **kwargs: object) -> object:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise ConnectionError("disconnect")
        return await self.inner.post(url, **kwargs)


class _DownClient:
    async def get(self, url: str, **kwargs: object) -> object:
        raise ConnectionError("api down")

    async def post(self, url: str, **kwargs: object) -> object:
        raise ConnectionError("api down")


def _progress(interrupt_id: str) -> dict[str, object]:
    return {
        "status": "waiting",
        "recovery": {
            "interrupt_id": interrupt_id,
            "expected_plan_version": 2,
            "expected_manifest_fingerprint": "manifest-1",
        },
    }


@pytest.mark.asyncio
async def test_one_disconnect_inside_the_window_does_not_exit_3(tmp_path) -> None:
    module = _driver()
    inner = _RecordingClient(_routes())
    result = await module.run_smoke_driver(
        client=_DisconnectClient(inner, failures=1),
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-disconnect",
    )
    assert result.exit_code == 0
    assert result.session.generation_passed is True
    assert result.api_calls > 0


@pytest.mark.asyncio
async def test_api_failure_for_sixty_one_minutes_exits_3(tmp_path) -> None:
    module = _driver()
    ticks = {"n": 0}

    def clock():
        ticks["n"] += 1
        return START + timedelta(minutes=ticks["n"])

    result = await module.run_smoke_driver(
        client=_DownClient(),
        root=tmp_path,
        clock=clock,
        authorization=_grant(module),
        session_id="smoke-down",
    )
    assert result.exit_code == 3
    assert result.session.limits() == "api_failure_limit"


@pytest.mark.asyncio
async def test_recovery_422_does_not_increment_recovery_count(tmp_path) -> None:
    module = _driver()
    routes = _routes()
    routes[("GET", "/api/tasks/task-1/report/progress")] = (200, _progress("int-422"))
    routes[("POST", "/api/tasks/task-1/report/recovery")] = (422, {"detail": "ack"})
    result = await module.run_smoke_driver(
        client=_RecordingClient(routes),
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module, recovery_categories=("report_recovery",)),
        session_id="smoke-422",
    )
    assert result.exit_code != 0
    assert result.session.state.recovery_count == 0
    stored = json.loads((tmp_path / "smoke-422" / "session.json").read_text(encoding="utf-8"))
    assert stored["recovery_count"] == 0


@pytest.mark.asyncio
async def test_recovery_200_posts_execute_context(tmp_path) -> None:
    module = _driver()
    routes = _routes()
    routes[("GET", "/api/tasks/task-1/report/progress")] = (200, _progress("int-9"))
    routes[("POST", "/api/tasks/task-1/report/recovery")] = (
        200,
        {
            "execution_context": {
                "idempotency_key": "idem-recovery-1",
                "interrupt_id": "int-9",
                "expected_plan_version": 2,
                "expected_input_fingerprint": "sha256:input",
            }
        },
    )
    client = _RecordingClient(routes)
    result = await module.run_smoke_driver(
        client=client,
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module, recovery_categories=("report_recovery",)),
        session_id="smoke-recover",
    )
    recovery_at = next(
        index
        for index, (method, url, _body) in enumerate(client.requests)
        if method == "POST" and url.endswith("/report/recovery")
    )
    follow = [
        (index, body)
        for index, (method, url, body) in enumerate(client.requests)
        if method == "POST" and url.endswith("/execute") and index > recovery_at
    ]
    assert follow
    assert follow[0][1] == {
        "idempotency_key": "idem-recovery-1",
        "interrupt_id": "int-9",
        "expected_plan_version": 2,
        "expected_input_fingerprint": "sha256:input",
    }
    assert result.session.state.recovery_count == 1
    first_execute = next(
        body
        for method, url, body in client.requests
        if method == "POST" and url.endswith("/execute")
    )
    assert first_execute == {}


class _FollowUpExecuteClient:
    """The first execute stays on the route. The recovery follow-up does not."""

    def __init__(self, inner: _RecordingClient, follow_status: int) -> None:
        self.inner = inner
        self.follow_status = follow_status
        self._execute_posts = 0

    async def get(self, url: str, **kwargs: object) -> object:
        return await self.inner.get(url, **kwargs)

    async def post(self, url: str, **kwargs: object) -> object:
        response = await self.inner.post(url, **kwargs)
        if url.split("?", 1)[0].endswith("/execute"):
            self._execute_posts += 1
            if self._execute_posts > 1:
                return _Response(self.follow_status, {"status": "error"})
        return response


@pytest.mark.asyncio
async def test_recovery_execute_500_can_be_retried(tmp_path) -> None:
    module = _driver()
    routes = _routes()
    routes[("GET", "/api/tasks/task-1/report/progress")] = (200, _progress("int-500"))
    routes[("POST", "/api/tasks/task-1/report/recovery")] = (
        200,
        {
            "execution_context": {
                "idempotency_key": "idem-recovery-500",
                "interrupt_id": "int-500",
                "expected_plan_version": 2,
                "expected_input_fingerprint": "sha256:input",
            }
        },
    )
    inner = _RecordingClient(routes)
    result = await module.run_smoke_driver(
        client=_FollowUpExecuteClient(inner, 500),
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module, recovery_categories=("report_recovery",)),
        session_id="smoke-recover-500",
    )
    recovery_at = next(
        index
        for index, (method, url, _body) in enumerate(inner.requests)
        if method == "POST" and url.endswith("/report/recovery")
    )
    follow = [
        index
        for index, (method, url, _body) in enumerate(inner.requests)
        if method == "POST" and url.endswith("/execute") and index > recovery_at
    ]
    assert follow
    assert result.exit_code != 0
    assert result.session.state.recovery_count == 0
    assert "int-500" not in result.session.state.handled_interrupt_ids
    stored = json.loads((tmp_path / "smoke-recover-500" / "session.json").read_text(encoding="utf-8"))
    assert stored["recovery_count"] == 0
    later = _RecordingClient(routes)
    await module.run_smoke_driver(
        client=later,
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module, recovery_categories=("report_recovery",)),
        session_id="smoke-recover-500",
    )
    assert any(
        method == "POST" and url.endswith("/execute")
        for method, url, _body in later.requests
    )


class _TimeoutEventsClient:
    def __init__(self, inner: _RecordingClient) -> None:
        self.inner = inner

    async def get(self, url: str, **kwargs: object) -> object:
        if "/events" in str(url):
            raise TimeoutError("events timed out")
        return await self.inner.get(url, **kwargs)

    async def post(self, url: str, **kwargs: object) -> object:
        return await self.inner.post(url, **kwargs)


@pytest.mark.asyncio
async def test_event_timeout_leaves_task_event_seq(tmp_path) -> None:
    module = _driver()
    client = _RecordingClient(_routes())
    result = await module.run_smoke_driver(
        client=_TimeoutEventsClient(client),
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-event-timeout",
    )
    assert result.exit_code == 0
    assert result.session.generation_passed is True
    assert result.session.state.task_event_seq == 0


@pytest.mark.asyncio
async def test_scripted_task_event_does_not_replace_last_seq(tmp_path) -> None:
    module = _driver()
    routes = _routes()
    routes[("GET", "/api/tasks/task-1/events")] = (200, {"events": [{"seq": 1}]})
    client = _RecordingClient(routes)
    result = await module.run_smoke_driver(
        client=client,
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-events",
    )
    event_urls = [
        url
        for method, url, _body in client.requests
        if method == "GET" and "/events?" in url
    ]
    assert event_urls
    assert any("since=0" in url for url in event_urls)
    assert result.session.state.last_seq != 1
    assert result.session.state.last_seq > 1
    assert result.session.state.task_event_seq == 1
    stored = json.loads((tmp_path / "smoke-events" / "session.json").read_text(encoding="utf-8"))
    assert stored["task_event_seq"] == 1
    assert stored["last_seq"] == result.session.state.last_seq
    reopened = SmokeSession.open(tmp_path, "smoke-events", clock=_clock)
    assert reopened.state.task_event_seq == 1
    assert reopened.state.last_seq == result.session.state.last_seq


@pytest.mark.asyncio
async def test_same_error_thirty_minutes_later_does_not_move_progress(tmp_path) -> None:
    module = _driver()
    routes = _routes()
    routes[("GET", "/api/tasks/task-1")] = (
        200,
        {"task_id": "task-1", "status": "EXECUTING", "repo_urls": list(REPOS), "error": "same-boom"},
    )
    routes[("GET", "/api/tasks/task-1/report/versions")] = (200, [])
    first = await module.run_smoke_driver(
        client=_RecordingClient(routes),
        root=tmp_path,
        clock=lambda: START,
        authorization=_grant(module),
        session_id="smoke-later",
    )
    marked = first.session.state.last_substantive_at
    used = first.session.state.task_seconds_used
    second = await module.run_smoke_driver(
        client=_RecordingClient(routes),
        root=tmp_path,
        clock=lambda: START + timedelta(minutes=30),
        authorization=_grant(module),
        session_id="smoke-later",
    )
    assert second.session.state.last_substantive_at == marked
    assert second.session.state.task_seconds_used == used
    routes[("GET", "/api/tasks/task-1/report/versions")] = (200, [{"id": "snap-new", "version": 1}])
    third = await module.run_smoke_driver(
        client=_RecordingClient(routes),
        root=tmp_path,
        clock=lambda: START + timedelta(minutes=30),
        authorization=_grant(module),
        session_id="smoke-later",
    )
    assert third.session.state.last_substantive_at != marked


@pytest.mark.asyncio
async def test_empty_evidence_or_short_comparison_does_not_pass(tmp_path) -> None:
    module = _driver()
    empty = _routes()
    empty[("GET", "/api/tasks/task-1/evidence")] = (200, [])
    empty_result = await module.run_smoke_driver(
        client=_RecordingClient(empty),
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-empty",
    )
    assert empty_result.session.generation_passed is False
    assert empty_result.exit_code != 0
    short = _routes()
    short[("GET", "/api/tasks/task-1/comparison")] = (200, {"repo_urls": [KERAS]})
    short_result = await module.run_smoke_driver(
        client=_RecordingClient(short),
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-short",
    )
    assert short_result.session.generation_passed is False
    assert short_result.exit_code != 0


@pytest.mark.asyncio
async def test_unknown_error_pauses_without_lowering_counters(tmp_path) -> None:
    now = lambda: START
    session = SmokeSession.open(tmp_path, "smoke-unknown", clock=now, task_id="task-1")
    session.record_recovery("interrupt-1")
    session.record_transport()
    before = json.loads((tmp_path / "smoke-unknown" / "session.json").read_text(encoding="utf-8"))
    module = _driver()
    routes = _routes()
    routes[("GET", "/api/tasks/task-1")] = (
        200,
        {
            "task_id": "task-1",
            "status": "EXECUTING",
            "repo_urls": list(REPOS),
            "error": "unknown model result",
        },
    )
    result = await module.run_smoke_driver(
        client=_RecordingClient(routes),
        root=tmp_path,
        clock=now,
        authorization=_grant(module),
        session_id="smoke-unknown",
    )
    after = json.loads((tmp_path / "smoke-unknown" / "session.json").read_text(encoding="utf-8"))
    assert result.exit_code == 4
    assert after["recovery_count"] == before["recovery_count"] == 1
    assert after["transport_count"] == before["transport_count"] == 1
    assert after["task_seconds_used"] >= before["task_seconds_used"]


@pytest.mark.asyncio
async def test_same_clarification_answers_stop_instead_of_posting_twice(tmp_path) -> None:
    module = _driver()
    question = {
        "id": "q1",
        "required": True,
        "options": ["工程成熟度", "其他"],
        "answer": None,
    }
    routes = _routes()
    routes[("POST", "/api/tasks/task-1/plan")] = (
        200,
        {"proposed_steps": [{"id": "s1", "node_id": "repo_ingest"}], "clarifying_questions": [question]},
    )
    routes[("POST", "/api/tasks/task-1/clarifications")] = (
        200,
        {"clarifying_questions": [question]},
    )
    client = _RecordingClient(routes)
    result = await module.run_smoke_driver(
        client=client,
        root=tmp_path,
        clock=_clock,
        authorization=_grant(module),
        session_id="smoke-clarify",
    )
    posts = [path for method, path in client.calls if method == "POST" and path.endswith("/clarifications")]
    assert posts == ["/api/tasks/task-1/clarifications"]
    assert result.exit_code != 0
