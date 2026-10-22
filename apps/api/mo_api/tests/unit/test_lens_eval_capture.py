"""Fake-API capture. Outbound HTTP is forced to fail."""

from __future__ import annotations

import asyncio
import json
import urllib.request

import pytest

from mo_api.tests.evals.lens_eval_records import check_sha256
from mo_api.tests.evals.run_lens_eval import _run_guided, main


@pytest.fixture(autouse=True)
def _block_http(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("outbound HTTP is not allowed")

    monkeypatch.setattr(urllib.request, "urlopen", explode)


class _FakeApi:
    def __init__(self, guided: list[dict]) -> None:
        self.guided = list(guided)
        self.calls: list[tuple] = []

    def call(self, method: str, path: str, body: dict | None = None, timeout: float = 60):
        self.calls.append((method, path, body))
        if method == "POST" and path == "/api/conversations":
            return 201, {"id": "nb-1"}
        if method == "POST" and path.endswith("/sources"):
            return 201, {"id": "src"}
        if method == "GET" and "/sources/" in path:
            return 200, {"chunks": [{"ref": "S1.1"}]}
        if method == "GET" and path.endswith("/settings"):
            return 200, {"lens": "balanced", "revision": 1}
        if method == "POST" and path.endswith("/guided/start"):
            return 202, {}
        if method == "POST" and path.endswith("/guided/action"):
            return 202, {}
        if method == "GET" and path.endswith("/guided"):
            return 200, self.guided.pop(0)
        raise AssertionError((method, path))


def _session(extra: dict | None = None) -> dict:
    session = {
        "id": "s1",
        "phase": "checking",
        "busy": False,
        "error": None,
        "status": "active",
        "preference_snapshot": {"schema_version": 1, "lens": "balanced"},
        "lesson": {"body": "资料说明" * 3000 + "保留末尾"},
        "check": {"question": "队列满时 push 返回什么？", "kind": "short_answer"},
        "steps": [{"index": 0, "concept": "capacity", "mastery": None}],
        "hints": [],
        "feedback": [],
        "attempts": 0,
    }
    session.update(extra or {})
    return {"session": session, "weak_concepts": [], "suggested_goal": ""}


def _sample() -> dict:
    return {
        "id": "guided-balanced",
        "channel": "guided",
        "lens": "balanced",
        "prompt": "搞懂这个有界队列怎么限制内存。",
    }


def test_failed_turn_without_assistant_is_not_a_timeout() -> None:
    from mo_api.tests.evals.run_lens_eval import _chat_ready

    with pytest.raises(RuntimeError, match="RUN_LOG_REQUIRED"):
        _chat_ready(
            {
                "status": "failed",
                "active_turn_id": None,
                "failure": {"error_code": "RUN_LOG_REQUIRED"},
            },
            {"items": [{"role": "user", "turn_id": "t1", "content": "解释 push"}]},
            "t1",
        )
    print("failed turn kept RUN_LOG_REQUIRED")


def test_guided_capture_stores_public_fields_and_blocks_http() -> None:
    hint = _session({"hints": [{"text": "看返回值"}]})
    grade = _session({
        "hints": [{"text": "看返回值"}],
        "feedback": [{"verdict": "correct", "text": "对"}],
        "attempts": 1,
    })
    api = _FakeApi([_session(), _session(), hint, grade])
    check = _session()["session"]["check"]
    card = {
        "sample_id": "guided-balanced",
        "session_id": "s1",
        "check_sha256": check_sha256(check),
        "fixture_sha256": "fixture-1",
        "answer_text": "返回 False，调用方决定是否重试。",
        "answer_case": "correct",
    }
    result = _run_guided(api, _sample(), answer_cards=[card], fixture_sha256="fixture-1")
    lesson = result["stages"]["teach"]["view"]["session"]["lesson"]["body"]
    assert lesson.endswith("保留末尾")
    assert len(lesson) > 8000
    assert "state" not in result["stages"]["teach"]["view"]["session"]
    assert result["stages"]["hint"]["view"]["session"]["hints"]
    assert result["stages"]["grade"]["view"]["session"]["feedback"][0]["verdict"] == "correct"
    assert "mastery" in result["stages"]["grade"]["view"]["session"]["steps"][0]
    answers = [body for method, path, body in api.calls if method == "POST" and str(path).endswith("/guided/action") and body and body.get("action") == "answer"]
    assert answers == [{"action": "answer", "text": "返回 False，调用方决定是否重试。"}]
    print("lesson ending preserved")
    print("no required state field")
    print("hint grade mastery stored")
    print("outbound http blocked")


def test_mismatched_card_does_not_submit_a_fixed_answer() -> None:
    api = _FakeApi([_session(), _session(), _session({"hints": [{"text": "看返回值"}]})])
    card = {
        "sample_id": "guided-balanced",
        "session_id": "s1",
        "check_sha256": "0" * 64,
        "fixture_sha256": "fixture-1",
        "answer_text": "满的时候 push 返回 False，调用方自己决定要不要再试。",
    }
    result = _run_guided(api, _sample(), answer_cards=[card], fixture_sha256="fixture-1")
    assert result["status"] == "awaiting_oracle"
    assert result["answer_decision"]["status"] == "refused"
    assert not any(
        body and body.get("action") == "answer"
        for _method, _path, body in api.calls
    )
    print("mismatched check hash refused")


def test_summarize_cli_is_offline(tmp_path, capsys) -> None:
    record = {
        "sample_id": "waiting",
        "attempt_id": "w1",
        "channel": "guided",
        "status": "awaiting_oracle",
        "flags": [],
        "trace": None,
        "stages": {},
    }
    (tmp_path / "samples.jsonl").write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    (tmp_path / "expected-ids.json").write_text('["waiting"]', encoding="utf-8")
    code = main(["--summarize", "--out", str(tmp_path)])
    assert code == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["samples"][0]["complete"] is False
    print("awaiting_oracle not complete")


@pytest.mark.asyncio
async def test_transport_observer_follows_the_request_task() -> None:
    from mo_api.adapters.model_gateway.gateway import _transport_observer
    from mo_api.tests.evals.serve_lens_eval import wrap_app

    sink: list[dict] = []

    async def app(scope, receive, send):
        async def child() -> None:
            observer = _transport_observer.get()
            assert observer is not None
            observer("start", 1)

        await asyncio.create_task(child())

        async def send_response(message) -> None:
            return None

        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    wrapped = wrap_app(app, sink)

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        return None

    scope = {
        "type": "http",
        "headers": [(b"x-lens-sample", b"guided-balanced"), (b"x-lens-attempt", b"a1")],
    }
    await wrapped(scope, receive, send)
    assert sink[0]["sample_id"] == "guided-balanced"
    assert sink[0]["phase"] == "start"
    assert sink[0]["usage"] is None
    assert _transport_observer.get() is None
    print("transport observer follows the request task")
