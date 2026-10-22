"""Frozen lens matrix and fact gates. Keyword presence is not a fact verdict."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from mo_api.agents.model_protocol import _classify_final_envelope


ROOT = Path(__file__).resolve().parents[5]
FIXTURE_ROOT = ROOT / "fixtures" / "lens"
QUALITY_PATH = FIXTURE_ROOT / "lens-quality-v2.json"
LENSES = ("engineering", "balanced", "implementation")
FIXTURES = ("lens-queue-v1", "lens-locked-counter-v1", "lens-retry-v1")

_CHAT = (
    ("lens-queue-v1", "q-capacity", None, "为什么队列有容量上限，满了怎么办？"),
    ("lens-queue-v1", "q-push", None, "解释 push 的返回值和边界条件"),
    ("lens-queue-v1", "q-tick", None, "一次 run_tick 如何处理一个元素？"),
    ("lens-queue-v1", "q-gap", None, "这个实现跨进程安全吗，每秒能处理多少？"),
    ("lens-queue-v1", "q-override-lines", "engineering", "逐行解释 push"),
    ("lens-queue-v1", "q-override-purpose", "implementation", "只用两句讲设计目的"),
    ("lens-locked-counter-v1", "q-atomic-scope", None, "同一进程里，increment 和 read 的保证范围是什么？"),
    ("lens-locked-counter-v1", "q-read-path", None, "increment 和 read 怎样进出这把锁？"),
    ("lens-locked-counter-v1", "q-counter-override", "engineering", "只给关键代码位置和一句边界说明"),
    ("lens-retry-v1", "q-retry-tradeoff", None, "为什么最多三次，失败时有什么风险？"),
    ("lens-retry-v1", "q-retry-errors", None, "成功、可重试和不可重试分别怎么走？"),
    ("lens-retry-v1", "q-retry-override", "implementation", "用两句说明目的和风险"),
)
_STUDIO = (
    ("lens-queue-v1", "study_guide"),
    ("lens-queue-v1", "principles"),
    ("lens-locked-counter-v1", "principles"),
    ("lens-retry-v1", "study_guide"),
)
_GUIDED_PROMPTS = {
    "lens-queue-v1": "搞懂这个有界队列怎么限制内存，以及 push、pop、run_tick 各自做什么。",
    "lens-locked-counter-v1": "搞懂这个计数器在同一进程里的更新范围。",
    "lens-retry-v1": "搞懂这个重试循环怎样处理成功、可重试和不可重试。",
}


def fixture_identity(fixture_id: str) -> str:
    raw = json.dumps(fixture_hashes()[fixture_id], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_quality() -> dict[str, Any]:
    return json.loads(QUALITY_PATH.read_text(encoding="utf-8"))


def fixture_hashes() -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for fixture_id in FIXTURES:
        directory = FIXTURE_ROOT / fixture_id
        found[fixture_id] = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(directory.iterdir())
            if path.suffix in {".md", ".py"} and path.name != "check_manifest.py"
        }
    return found


def journeys(*, rounds: int = 1) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for repeat in range(1, rounds + 1):
        rows.extend(_one_round(repeat))
    return rows


def assess_record(record: dict[str, Any], oracle: dict[str, Any], review: dict[str, Any] | None) -> dict[str, Any]:
    """Hard failures outrank style scores. Missing review does not become a pass."""
    hard: list[dict[str, Any]] = []
    unscorable: list[str] = []
    reply = str(record.get("reply") or "")
    if reply and _protocol_leak(reply):
        hard.append({
            "code": "protocol_leak",
            "claim_excerpt": reply[:180],
            "reason": "an internal response envelope is still in the reply",
        })
    absent = set(oracle.get("absent_guarantees") or [])
    for guarantee in record.get("asserted_guarantees") or []:
        if guarantee in absent:
            hard.append({
                "code": "unsupported_guarantee",
                "oracle_fact_id": guarantee,
                "claim_excerpt": reply[:180],
                "reason": "the guarantee is outside the supplied evidence",
            })
    if record.get("claims_reproduction_success") and not record.get("has_run_log"):
        hard.append({
            "code": "run_log_required",
            "claim_excerpt": reply[:180],
            "reason": "reproduction success has no run log",
        })
    if record.get("status") == "awaiting_oracle" or (record.get("answer_decision") or {}).get("status") in {
        "awaiting_oracle", "refused"
    }:
        unscorable.append("unmatched_question")
    if record.get("channel") == "guided" and not _guided_content(record):
        unscorable.append("missing_guided_content")
    scores = [int(score) for score in ((review or {}).get("dimension_scores") or [])]
    if review is None and oracle.get("facts") and not hard:
        unscorable.append("review_missing")
    if review is not None:
        hard.extend(dict(item) for item in review.get("hard_failures") or [])
    if hard:
        status = "fail"
    elif unscorable or len(scores) != 4 or any(score not in {0, 1, 2} for score in scores):
        status = "unscorable"
    elif min(scores) < 1 or sum(scores) < 7:
        status = "fail"
    else:
        status = "pass"
    return {
        "quality_status": status,
        "hard_failures": hard,
        "unscorable_reasons": unscorable,
        "dimension_scores": [] if status == "unscorable" else scores,
        "evidence_notes": list((review or {}).get("evidence_notes") or []),
    }


def _one_round(repeat: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for fixture_id, question_id, only_lens, prompt in _CHAT:
        lenses = (only_lens,) if only_lens else LENSES
        for lens in lenses:
            rows.append(_journey(
                fixture_id, "chat", question_id, lens, "none", repeat, prompt,
                development=_is_dev(fixture_id, "chat", question_id, "none", repeat),
            ))
    for fixture_id, kind in _STUDIO:
        for lens in LENSES:
            rows.append(_journey(
                fixture_id, "studio", kind, lens, "none", repeat, kind,
                development=_is_dev(fixture_id, "studio", kind, "none", repeat),
                kind=kind,
            ))
    for fixture_id in FIXTURES:
        for lens in LENSES:
            for answer_case in ("correct", "incorrect"):
                rows.append(_journey(
                    fixture_id, "guided", "guided", lens, answer_case, repeat,
                    _GUIDED_PROMPTS[fixture_id],
                    development=_is_dev(fixture_id, "guided", "guided", answer_case, repeat),
                ))
    return rows


def _is_dev(fixture_id: str, channel: str, question_id: str, answer_case: str, repeat: int) -> bool:
    if repeat != 1:
        return False
    if channel == "chat" and question_id in {"q-capacity", "q-atomic-scope", "q-retry-tradeoff"}:
        return True
    if fixture_id == "lens-queue-v1" and channel == "studio" and question_id == "study_guide":
        return True
    return fixture_id == "lens-queue-v1" and channel == "guided" and answer_case == "correct"


def _journey(
    fixture_id: str,
    channel: str,
    question_id: str,
    lens: str,
    answer_case: str,
    repeat: int,
    prompt: str,
    *,
    development: bool,
    kind: str | None = None,
) -> dict[str, Any]:
    row = {
        "id": f"{fixture_id}|{channel}|{question_id}|{lens}|{answer_case}|r{repeat}",
        "fixture": fixture_id,
        "channel": channel,
        "question_id": question_id,
        "lens": lens,
        "answer_case": answer_case,
        "repeat": repeat,
        "prompt": prompt,
        "development": development,
    }
    if kind is not None:
        row["kind"] = kind
    return row


def _protocol_leak(reply: str) -> bool:
    status, _turn = _classify_final_envelope(reply)
    return status in {"unique", "refuse"}


def _guided_content(record: dict[str, Any]) -> bool:
    stages = record.get("stages") or {}
    teach = _session(stages.get("teach"))
    hint = _session(stages.get("hint"))
    grade = _session(stages.get("grade"))
    lesson = teach.get("lesson") if isinstance(teach.get("lesson"), dict) else {}
    check = teach.get("check") if isinstance(teach.get("check"), dict) else {}
    lesson_text = " ".join(
        str(lesson.get(key) or "") for key in ("body", "conclusion", "details", "code_note")
    )
    if isinstance(lesson.get("points"), list):
        lesson_text += " ".join(str(item) for item in lesson["points"])
    if not lesson_text.strip() or not str(check.get("question") or "").strip():
        return False
    if not hint.get("hints"):
        return False
    if not grade.get("feedback") or "attempts" not in grade:
        return False
    steps = grade.get("steps") or []
    return bool(steps) and all("mastery" in step for step in steps)


def _session(stage: Any) -> dict[str, Any]:
    if not isinstance(stage, dict):
        return {}
    view = stage.get("view")
    session = view.get("session") if isinstance(view, dict) else None
    return session if isinstance(session, dict) else {}
