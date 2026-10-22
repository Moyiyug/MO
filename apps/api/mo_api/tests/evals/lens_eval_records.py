"""Offline record contract for the lens eval. No prompts and no model calls."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any


GUIDED_STAGES = ("plan", "teach", "hint", "grade")
SCHEMA_VERSION = 1
_CHECK_KEYS = ("question", "kind", "options", "code", "code_ref")
_IDENTITY_KEYS = (
    "schema_version",
    "prompt_sha256",
    "fixture_sha256",
    "code_sha256",
    "rubric_sha256",
    "oracle_sha256",
)


class ManifestMismatch(RuntimeError):
    """The run directory was built with a different prompt, fixture, code, or rubric."""


class DamagedRecord(RuntimeError):
    """A JSONL row cannot be parsed. The file is left unchanged."""


class DuplicateAttempt(RuntimeError):
    """A terminal sample or progress event id was already stored."""


def capture_guided_stage(stage: str, view: dict[str, Any]) -> dict[str, Any]:
    """Deep-copy one public Guided view. Raises ValueError when the stage is unusable."""
    if stage not in GUIDED_STAGES:
        raise ValueError(f"unknown guided stage: {stage}")
    if not isinstance(view, dict):
        raise ValueError("guided view is missing")
    session = view.get("session")
    if not isinstance(session, dict):
        raise ValueError("guided session is missing")
    if session.get("error"):
        raise ValueError("guided session error")
    # Idle is null or false. A job name such as "plan" means the session is still running.
    if session.get("busy"):
        raise ValueError("guided session is still busy")
    _require_stage_fields(stage, session)
    return {"stage": stage, "view": copy.deepcopy(view)}


def check_sha256(check: dict[str, Any] | None) -> str:
    """Hash the public question. Timestamps and hidden answers are not included."""
    payload = {key: (check or {}).get(key) for key in _CHECK_KEYS}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def select_answer_card(
    check: dict[str, Any] | None,
    cards: list[dict[str, Any]],
    *,
    sample_id: str,
    session_id: str,
    fixture_sha256: str,
    answer_case: str | None = None,
) -> dict[str, Any]:
    """Pick the pre-approved card for this exact question, or refuse to invent one."""
    digest = check_sha256(check)
    owned = [
        card for card in cards
        if card.get("sample_id") == sample_id or card.get("session_id") == session_id
    ]
    matched = [
        card for card in cards
        if card.get("check_sha256") == digest and card.get("fixture_sha256") == fixture_sha256
    ]
    if answer_case is not None:
        owned = [card for card in owned if card.get("answer_case") in {None, answer_case}]
        matched = [card for card in matched if card.get("answer_case") == answer_case]
    if owned and not any(card.get("check_sha256") == digest for card in owned):
        return {"status": "refused", "reason": "check_hash_mismatch", "check_sha256": digest}
    usable = [
        card for card in matched
        if card.get("sample_id") in {None, sample_id} and card.get("session_id") in {None, session_id}
    ]
    if len(usable) != 1:
        return {"status": "awaiting_oracle", "check_sha256": digest}
    return {"status": "matched", "check_sha256": digest, "card": usable[0]}


def manifest_identity(manifest: dict[str, Any]) -> str:
    body = {key: manifest.get(key) for key in _IDENTITY_KEYS}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def append_attempt(directory: Path, record: dict[str, Any], manifest: dict[str, Any]) -> None:
    """Append one attempt. A changed manifest refuses the write and leaves the file."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "run-manifest.json"
    identity = manifest_identity(manifest)
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if manifest_identity(existing) != identity:
            raise ManifestMismatch("run manifest changed; start a new directory")
    else:
        path.write_text(
            json.dumps({**manifest, "identity": identity}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    samples = directory / "samples.jsonl"
    if record.get("attempt_id") and _terminal_attempt_ids(samples) & {record["attempt_id"]}:
        raise DuplicateAttempt(record["attempt_id"])
    with samples.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def append_progress(directory: Path, event: dict[str, Any]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "progress.jsonl"
    event_id = event.get("event_id")
    if event_id and event_id in _event_ids(path):
        raise DuplicateAttempt(event_id)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read every row. A damaged tail raises and does not rewrite the file."""
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as exc:
            raise DamagedRecord(f"{path.name} line {index} is damaged") from exc
        if not isinstance(parsed, dict):
            raise DamagedRecord(f"{path.name} line {index} is not an object")
        rows.append(parsed)
    return rows


def validate_sample(record: dict[str, Any]) -> list[str]:
    """Structural problems. Keyword hits are not a factual pass."""
    flags: list[str] = []
    guided = record.get("channel") == "guided" or "stages" in record
    if guided:
        stages = record.get("stages") or {}
        names = ("plan", "teach", "hint") if record.get("status") == "awaiting_oracle" else GUIDED_STAGES
        for name in names:
            stage = stages.get(name)
            if not isinstance(stage, dict) or "view" not in stage:
                flags.append(f"missing_stage:{name}")
            elif stage.get("capture_error"):
                flags.append(f"capture_error:{name}")
        teach = _session(stages.get("teach"))
        hint = _session(stages.get("hint"))
        if teach and hint:
            teach_question = (teach.get("check") or {}).get("question")
            hint_question = (hint.get("check") or {}).get("question")
            if teach_question != hint_question:
                flags.append("hint_question_mismatch")
            if len(hint.get("hints") or []) <= len(teach.get("hints") or []):
                flags.append("hint_not_added")
        grade = _session(stages.get("grade"))
        if grade and record.get("status") != "awaiting_oracle":
            if not grade.get("feedback"):
                flags.append("missing_feedback")
            if "attempts" not in grade:
                flags.append("missing_attempts")
            for step in grade.get("steps") or []:
                if "mastery" not in step:
                    flags.append("missing_mastery")
    if not record.get("trace"):
        flags.append("missing_trace")
    if record.get("flags"):
        flags.append("error_flags")
    if record.get("status") == "awaiting_oracle":
        flags.append("awaiting_oracle")
    if record.get("status") in {"run_error", "capture_error", "interrupted", "budget_stopped"}:
        flags.append(str(record["status"]))
    return flags


def summarize_attempts(
    records: list[dict[str, Any]],
    expected_ids: list[str],
    *,
    progress: list[dict[str, Any]],
) -> dict[str, Any]:
    """Recompute from stored rows. A later success does not erase an earlier failure."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        grouped.setdefault(str(record.get("sample_id")), []).append(record)
    terminal_ids = {record.get("attempt_id") for record in records if record.get("attempt_id")}
    open_attempts = [
        event for event in progress
        if event.get("attempt_id") not in terminal_ids
        and event.get("status") in {"running", "awaiting_oracle"}
    ]
    samples: list[dict[str, Any]] = []
    for sample_id in expected_ids:
        attempts = grouped.get(sample_id, [])
        problems: list[str] = []
        if not attempts and not any(event.get("sample_id") == sample_id for event in open_attempts):
            problems.append("missing_sample")
        for attempt in attempts:
            problems.extend(validate_sample(attempt))
        failed = [attempt for attempt in attempts if _failed_attempt(attempt)]
        samples.append({
            "sample_id": sample_id,
            "attempts": len(attempts),
            "first_status": None if not attempts else attempts[0].get("status"),
            "latest_status": None if not attempts else attempts[-1].get("status"),
            "failures": len(failed),
            "problems": problems,
            "complete": bool(attempts) and not problems and not failed,
        })
    failure_count = sum(item["failures"] for item in samples)
    incomplete = any(not item["complete"] for item in samples) or bool(open_attempts)
    return {
        "failures": failure_count,
        "open_attempts": len(open_attempts),
        "samples": samples,
        "exit_code": 0 if failure_count == 0 and not incomplete else 1,
    }


def _require_stage_fields(stage: str, session: dict[str, Any]) -> None:
    steps = session.get("steps")
    if stage == "plan":
        if not isinstance(steps, list) or not steps:
            raise ValueError("plan steps are missing")
        if not isinstance(session.get("preference_snapshot"), dict) or not session.get("preference_snapshot"):
            raise ValueError("plan snapshot is missing")
        return
    check = session.get("check") if isinstance(session.get("check"), dict) else {}
    if stage == "teach":
        lesson = session.get("lesson")
        if not isinstance(lesson, dict) or not _lesson_text(lesson):
            raise ValueError("teach lesson is missing")
        if not str(check.get("question") or "").strip():
            raise ValueError("teach question is missing")
        return
    if stage == "hint":
        if not str(check.get("question") or "").strip():
            raise ValueError("hint question is missing")
        hints = session.get("hints")
        if not isinstance(hints, list) or not hints:
            raise ValueError("hint text is missing")
        return
    feedback = session.get("feedback")
    if not isinstance(feedback, list) or not feedback:
        raise ValueError("grade feedback is missing")
    for item in feedback:
        if not isinstance(item, dict) or item.get("verdict") not in {"correct", "partial", "incorrect"}:
            raise ValueError("grade verdict is missing")
    if not isinstance(session.get("attempts"), int):
        raise ValueError("grade attempts are missing")
    if not isinstance(steps, list) or not steps or any("mastery" not in step for step in steps):
        raise ValueError("grade mastery is missing")


def _lesson_text(lesson: dict[str, Any]) -> str:
    """Public lessons use conclusion/points/details. body is only the older fixture shape."""
    parts = [str(lesson.get(key) or "") for key in ("body", "conclusion", "details", "code_note")]
    points = lesson.get("points") or []
    if isinstance(points, list):
        parts.extend(str(item) for item in points)
    return " ".join(part.strip() for part in parts if part.strip())


def _session(stage: Any) -> dict[str, Any]:
    if not isinstance(stage, dict):
        return {}
    view = stage.get("view")
    if not isinstance(view, dict):
        return {}
    session = view.get("session")
    return session if isinstance(session, dict) else {}


def _failed_attempt(record: dict[str, Any]) -> bool:
    if record.get("status") in {"run_error", "capture_error", "interrupted", "budget_stopped"}:
        return True
    if record.get("flags"):
        return True
    return any(
        flag.startswith("missing_") or flag in {"error_flags", "run_error", "capture_error"}
        for flag in validate_sample(record)
    )


def _terminal_attempt_ids(path: Path) -> set[str]:
    found: set[str] = set()
    for record in load_jsonl(path):
        attempt_id = record.get("attempt_id")
        if attempt_id and record.get("status") != "running":
            found.add(str(attempt_id))
    return found


def _event_ids(path: Path) -> set[str]:
    return {str(event["event_id"]) for event in load_jsonl(path) if event.get("event_id")}
