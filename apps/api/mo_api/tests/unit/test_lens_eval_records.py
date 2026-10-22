"""Offline record contract. Outbound HTTP is forced to fail."""

from __future__ import annotations

import urllib.request

import pytest

from mo_api.tests.evals.lens_eval_records import (
    DamagedRecord,
    ManifestMismatch,
    append_attempt,
    append_progress,
    capture_guided_stage,
    check_sha256,
    load_jsonl,
    select_answer_card,
    summarize_attempts,
)


@pytest.fixture(autouse=True)
def _block_http(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("outbound HTTP is not allowed")

    monkeypatch.setattr(urllib.request, "urlopen", explode)


def _view() -> dict:
    return {"session": {
        "id": "s1", "phase": "checking", "busy": False, "error": None,
        "preference_snapshot": {"schema_version": 1, "lens": "balanced"},
        "lesson": {"body": "资料说明" * 3000 + "保留末尾"},
        "check": {"question": "队列满时 push 返回什么？", "kind": "short_answer"},
        "steps": [{"index": 0, "concept": "capacity", "mastery": None}],
        "hints": [], "feedback": [], "attempts": 0,
    }, "weak_concepts": [], "suggested_goal": ""}


def test_capture_keeps_public_lesson_without_state() -> None:
    view = _view()
    result = capture_guided_stage("teach", view)
    assert result["view"]["session"]["lesson"]["body"].endswith("保留末尾")
    assert len(result["view"]["session"]["lesson"]["body"]) > 8000
    assert "state" not in result["view"]["session"]
    view["session"]["check"]["question"] = "被调用者修改"
    assert result["view"]["session"]["check"]["question"] == "队列满时 push 返回什么？"
    public = _view()
    public["session"]["lesson"] = {
        "conclusion": "队列满时返回 False。",
        "points": ["调用方决定是否重试。"],
    }
    public["session"]["busy"] = None
    kept = capture_guided_stage("teach", public)
    assert kept["view"]["session"]["lesson"]["conclusion"].endswith("False。")
    idle = _view()
    idle["session"]["busy"] = None
    assert capture_guided_stage("teach", idle)["view"]["session"]["busy"] is None
    running = _view()
    running["session"]["busy"] = "plan"
    with pytest.raises(ValueError):
        capture_guided_stage("teach", running)
    print("lesson ending preserved")
    print("no required state field")


def test_mismatched_check_hash_is_refused_and_unmatched_waits() -> None:
    check = {"question": "队列满时 push 返回什么？", "kind": "short_answer"}
    wrong = {
        "sample_id": "guided-balanced",
        "session_id": "s1",
        "check_sha256": "0" * 64,
        "fixture_sha256": "fixture-1",
        "answer_text": "满的时候 push 返回 False，调用方自己决定要不要再试。",
    }
    refused = select_answer_card(
        check, [wrong], sample_id="guided-balanced", session_id="s1", fixture_sha256="fixture-1",
    )
    assert refused["status"] == "refused"
    assert "answer_text" not in refused
    waiting = select_answer_card(
        check, [], sample_id="guided-balanced", session_id="s1", fixture_sha256="fixture-1",
    )
    assert waiting["status"] == "awaiting_oracle"
    card = {
        **wrong,
        "check_sha256": check_sha256(check),
        "answer_text": "返回 False，调用方决定是否重试。",
    }
    matched = select_answer_card(
        check, [card], sample_id="guided-balanced", session_id="s1", fixture_sha256="fixture-1",
    )
    assert matched["status"] == "matched"
    assert matched["card"]["answer_text"] == "返回 False，调用方决定是否重试。"
    print("mismatched check hash refused")


def _good(sample_id: str, status: str = "completed", **extra: object) -> dict:
    teach = _view()
    hint = _view()
    hint["session"]["hints"] = [{"text": "看返回值"}]
    grade = _view()
    grade["session"]["hints"] = [{"text": "看返回值"}]
    grade["session"]["feedback"] = [{"verdict": "correct", "text": "对"}]
    grade["session"]["attempts"] = 1
    record = {
        "sample_id": sample_id,
        "attempt_id": extra.pop("attempt_id", sample_id + "-a"),
        "channel": "guided",
        "status": status,
        "flags": extra.pop("flags", []),
        "trace": extra.pop("trace", {"recipe": "notebook.tutor", "request_hash": "abc"}),
        "stages": {
            "plan": {"stage": "plan", "view": _view()},
            "teach": {"stage": "teach", "view": teach},
            "hint": {"stage": "hint", "view": hint},
            "grade": {"stage": "grade", "view": grade},
        },
    }
    record.update(extra)
    return record


def test_summary_keeps_old_failures_flags_and_missing_evidence() -> None:
    records = [
        _good("old", status="run_error", attempt_id="old-1", flags=["run_error"], trace=None),
        _good("old", attempt_id="old-2"),
        _good("flagged", flags=["bad_citation:S9.9"]),
        _good("bare", stages={}),
        _good("notrace", trace=None),
        {
            "sample_id": "waiting",
            "attempt_id": "waiting-1",
            "channel": "guided",
            "status": "awaiting_oracle",
            "flags": [],
            "trace": None,
            "stages": {"plan": {"view": _view()}, "teach": {"view": _view()}, "hint": {"view": _view()}},
        },
    ]
    summary = summarize_attempts(
        records,
        ["old", "flagged", "bare", "notrace", "waiting"],
        progress=[{"sample_id": "open", "attempt_id": "open-1", "status": "running", "event_id": "e1"}],
    )
    old = next(item for item in summary["samples"] if item["sample_id"] == "old")
    assert old["failures"] >= 1
    assert old["first_status"] == "run_error"
    assert old["latest_status"] == "completed"
    assert summary["exit_code"] == 1
    assert all(not item["complete"] for item in summary["samples"])
    assert summary["open_attempts"] == 1
    print("old failure still visible")
    print("flags fail the summary")
    print("missing stage fails the summary")
    print("missing trace fails the summary")
    print("awaiting_oracle not complete")


def test_version_mismatch_refuses_to_append_and_damaged_tail_is_kept(tmp_path) -> None:
    manifest = {
        "schema_version": 1,
        "prompt_sha256": "p1",
        "fixture_sha256": "f1",
        "code_sha256": "c1",
        "rubric_sha256": "r1",
        "oracle_sha256": "o1",
    }
    append_attempt(tmp_path, {"sample_id": "s", "attempt_id": "a1", "status": "run_error"}, manifest)
    changed = {**manifest, "prompt_sha256": "p2"}
    before = (tmp_path / "samples.jsonl").read_bytes()
    with pytest.raises(ManifestMismatch):
        append_attempt(tmp_path, {"sample_id": "s", "attempt_id": "a2", "status": "completed"}, changed)
    assert (tmp_path / "samples.jsonl").read_bytes() == before
    path = tmp_path / "samples.jsonl"
    path.write_bytes(before + b"\n{not-json\n")
    damaged = path.read_bytes()
    with pytest.raises(DamagedRecord):
        load_jsonl(path)
    assert path.read_bytes() == damaged
    append_progress(tmp_path, {"event_id": "e1", "attempt_id": "a1", "status": "running"})
    with pytest.raises(Exception):
        append_progress(tmp_path, {"event_id": "e1", "attempt_id": "a1", "status": "running"})
    print("version mismatch refused append")
    print("damaged tail kept")
