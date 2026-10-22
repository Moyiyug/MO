"""Opt-in lens quality run. Pytest does not collect this module.

``--help`` and ``--dry-run`` make zero model calls. ``--live`` talks to an
already running isolated API and uses only the production chat, Studio, and
guided endpoints. It does not assemble a lens prompt or call a recipe itself.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[3]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from mo_api.tests.evals.lens_eval_records import (
    DamagedRecord,
    ManifestMismatch,
    append_attempt,
    capture_guided_stage,
    load_jsonl,
    select_answer_card,
    summarize_attempts,
)

ROOT = Path(__file__).resolve().parents[5]
FIXTURE = ROOT / "fixtures" / "lens" / "lens-queue-v1"
LENSES = ("engineering", "balanced", "implementation")
CHAT_IDS = ("q-capacity", "q-push", "q-tick", "q-gap")
STUDIO_KINDS = ("study_guide", "principles")
RECIPES = {
    "chat": "agent.turn_fast or agent.turn_thinking",
    "studio": "notebook.studio",
    "guided_plan": "notebook.tutor_plan",
    "guided_phase": "notebook.tutor",
}


def _fixture_files(fixture_id: str = "lens-queue-v1") -> list[Path]:
    directory = ROOT / "fixtures" / "lens" / fixture_id
    return [path for path in sorted(directory.iterdir()) if path.suffix in {".md", ".py"} and path.name != "check_manifest.py"]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_manifest() -> dict:
    return json.loads((FIXTURE / "manifest.json").read_text(encoding="utf-8"))


def _questions(manifest: dict) -> list[dict]:
    return list(manifest["questions"])


def _plan(manifest: dict | None = None) -> list[dict]:
    """One frozen round. The manifest argument stays so older callers still load it."""
    del manifest
    from mo_api.tests.evals.lens_eval_quality import journeys

    return journeys(rounds=1)


def _dry_run() -> int:
    import runpy

    from mo_api.tests.evals.lens_eval_quality import fixture_hashes, journeys

    runpy.run_path(str(FIXTURE / "check_manifest.py"), run_name="__main__")
    manifest = _load_manifest()
    one = journeys(rounds=1)
    two = journeys(rounds=2)
    summary = {
        "mode": "dry-run",
        "model_calls": 0,
        "fixture": manifest["fixture"],
        "fixture_version": manifest["version"],
        "fixture_hashes": fixture_hashes(),
        "journeys_per_round": len(one),
        "unique_ids_per_round": len({item["id"] for item in one}),
        "journeys_two_rounds": len(two),
        "unique_ids_two_rounds": len({item["id"] for item in two}),
        "development_set": sum(1 for item in one if item["development"]),
        "samples": len(one),
        "channels": {name: sum(1 for sample in one if sample["channel"] == name) for name in ("chat", "studio", "guided")},
        "ids": [item["id"] for item in one],
        "recipes_used_by_product": RECIPES,
        "endpoints": [
            "POST /api/conversations",
            "POST /api/notebooks/{id}/sources",
            "PATCH /api/notebooks/{id}/settings",
            "POST /api/conversations/{id}/messages",
            "POST /api/notebooks/{id}/studio",
            "POST /api/notebooks/{id}/guided/start",
            "POST /api/notebooks/{id}/guided/action",
        ],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.sample_id = ""
        self.attempt_id = ""

    def call(self, method: str, path: str, body: dict | None = None, timeout: float = 60) -> tuple[int, dict | list | None]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"} if data is not None else {}
        if self.sample_id:
            headers["X-Lens-Sample"] = self.sample_id
            headers["X-Lens-Attempt"] = self.attempt_id
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
                return response.status, json.loads(raw.decode("utf-8")) if raw else None
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                parsed = {"raw": raw[:300]}
            return exc.code, parsed


def _require_isolated(base: str) -> None:
    if ":8000" in base or base.rstrip("/").endswith(":8000"):
        raise SystemExit("refusing port 8000; point --base-url at the isolated lens server")


def _settings(api: Api, notebook_id: str) -> dict:
    status, body = api.call("GET", f"/api/notebooks/{notebook_id}/settings")
    if status != 200 or not isinstance(body, dict):
        raise RuntimeError(f"settings read failed: {status}")
    return body


def _set_lens(api: Api, notebook_id: str, lens: str) -> dict:
    current = _settings(api, notebook_id)
    if current.get("lens") == lens:
        return current
    status, body = api.call(
        "PATCH",
        f"/api/notebooks/{notebook_id}/settings",
        {"lens": lens, "expected_revision": current["revision"]},
    )
    if status != 200 or not isinstance(body, dict):
        raise RuntimeError(f"lens patch failed: {status} {body}")
    return body


def _add_sources(api: Api, notebook_id: str, fixture_id: str = "lens-queue-v1") -> list[str]:
    refs: list[str] = []
    for path in _fixture_files(fixture_id):
        status, body = api.call(
            "POST",
            f"/api/notebooks/{notebook_id}/sources",
            {"kind": "text", "title": path.name, "text": path.read_text(encoding="utf-8")},
            timeout=120,
        )
        if status != 201 or not isinstance(body, dict):
            raise RuntimeError(f"source add failed for {path.name}: {status} {body}")
        detail_status, detail = api.call("GET", f"/api/notebooks/{notebook_id}/sources/{body['id']}")
        if detail_status == 200 and isinstance(detail, dict):
            refs.extend(str(chunk.get("ref")) for chunk in detail.get("chunks") or [] if chunk.get("ref"))
    return refs


def _create_notebook(api: Api, title: str) -> str:
    status, body = api.call("POST", "/api/conversations", {"title": title})
    if status != 201 or not isinstance(body, dict):
        raise RuntimeError(f"create failed: {status} {body}")
    return str(body["id"])


def _chat_ready(conversation: dict, messages: dict, turn_id: str) -> dict | None:
    """The assistant message for this accept. An older assistant is not this turn."""
    failure = conversation.get("failure") or {}
    if conversation.get("status") == "failed" or failure.get("error_code"):
        raise RuntimeError(str(failure.get("error_code") or "conversation_failed"))
    if conversation.get("active_turn_id"):
        return None
    items = messages.get("items") or []
    assistant = next(
        (
            item for item in reversed(items)
            if item.get("role") == "assistant" and item.get("content") and item.get("turn_id") == turn_id
        ),
        None,
    )
    if assistant is None:
        return None
    user = next((item for item in reversed(items) if item.get("role") == "user" and item.get("turn_id") == turn_id), None)
    if user is None:
        user = next((item for item in reversed(items) if item.get("role") == "user"), None)
    return {
        "conversation": conversation,
        "user": user,
        "assistant": assistant,
        "active_turn_preference_snapshot": conversation.get("active_turn_preference_snapshot"),
    }


def _wait_chat(api: Api, notebook_id: str, timeout: float, turn_id: str) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, body = api.call("GET", f"/api/conversations/{notebook_id}")
        if status == 200 and isinstance(body, dict):
            msg_status, messages = api.call("GET", f"/api/conversations/{notebook_id}/messages?limit=20")
            if msg_status == 200 and isinstance(messages, dict):
                ready = _chat_ready(body, messages, turn_id)
                if ready is not None:
                    return ready
        time.sleep(2)
    raise TimeoutError(notebook_id)


def _note_if_terminal(note: dict | None) -> dict | None:
    if not note or note.get("status") not in {"ready", "failed"}:
        return None
    if note.get("status") == "failed":
        raise RuntimeError("studio note failed")
    return note


def _wait_note(api: Api, notebook_id: str, note_id: str, timeout: float) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, notes = api.call("GET", f"/api/notebooks/{notebook_id}/notes")
        if status == 200 and isinstance(notes, list):
            match = next((note for note in notes if note.get("id") == note_id), None)
            terminal = _note_if_terminal(match)
            if terminal is not None:
                return terminal
        time.sleep(3)
    raise TimeoutError(note_id)


def _wait_guided(api: Api, notebook_id: str, timeout: float) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, body = api.call("GET", f"/api/notebooks/{notebook_id}/guided")
        if status == 200 and isinstance(body, dict):
            session = body.get("session") or {}
            if session.get("error") or session.get("status") == "failed":
                return body
            # null and false mean idle. A job name means the background step is still running.
            if session and not session.get("busy"):
                return body
        time.sleep(2)
    raise TimeoutError(notebook_id)


def _run_chat(api: Api, sample: dict) -> dict:
    notebook_id = _create_notebook(api, sample["id"])
    refs = _add_sources(api, notebook_id, sample.get("fixture", "lens-queue-v1"))
    saved = _set_lens(api, notebook_id, sample["lens"])
    status, accepted = api.call(
        "POST",
        f"/api/conversations/{notebook_id}/messages",
        {"content": sample["prompt"], "idempotency_key": uuid.uuid4().hex},
    )
    if status not in {200, 202} or not isinstance(accepted, dict):
        raise RuntimeError(f"message rejected: {status} {accepted}")
    turn_id = str(accepted.get("turn_id") or "")
    if not turn_id:
        raise RuntimeError("message accept did not return turn_id")
    finished = _wait_chat(api, notebook_id, 240, turn_id)
    return {
        **sample,
        "notebook_id": notebook_id,
        "settings_lens": saved.get("lens"),
        "settings_revision": saved.get("revision"),
        "turn_id": turn_id,
        "accepted_snapshot": accepted.get("preference_snapshot"),
        "message_snapshot": (finished.get("user") or {}).get("preference_snapshot"),
        "reply": (finished.get("assistant") or {}).get("content") or "",
        "refs": refs,
        "recipe": RECIPES["chat"],
    }


def _run_studio(api: Api, sample: dict) -> dict:
    notebook_id = _create_notebook(api, sample["id"])
    refs = _add_sources(api, notebook_id, sample.get("fixture", "lens-queue-v1"))
    saved = _set_lens(api, notebook_id, sample["lens"])
    status, note = api.call("POST", f"/api/notebooks/{notebook_id}/studio", {"kind": sample["kind"]})
    if status not in {200, 202} or not isinstance(note, dict):
        raise RuntimeError(f"studio start failed: {status} {note}")
    finished = _wait_note(api, notebook_id, note["id"], 300)
    return {
        **sample,
        "notebook_id": notebook_id,
        "note_id": finished.get("id"),
        "status": finished.get("status"),
        "settings_lens": saved.get("lens"),
        "snapshot": (finished.get("meta") or {}).get("preference_snapshot"),
        "reply": finished.get("content") or "",
        "refs": refs,
        "recipe": RECIPES["studio"],
    }


def _guided_action(api: Api, notebook_id: str, action: str, text: str | None = None) -> dict:
    body: dict = {"action": action}
    if text is not None:
        body["text"] = text
    status, view = api.call("POST", f"/api/notebooks/{notebook_id}/guided/action", body)
    if status not in {200, 202} or not isinstance(view, dict):
        raise RuntimeError(f"guided {action} failed: {status} {view}")
    return _wait_guided(api, notebook_id, 360)


def _capture_stage(stage: str, view: dict) -> dict:
    try:
        return capture_guided_stage(stage, view)
    except ValueError as exc:
        return {"stage": stage, "view": json.loads(json.dumps(view)), "capture_error": str(exc)}


def _guided_failed(view: dict) -> bool:
    session = view.get("session") or {}
    return bool(session.get("error") or session.get("status") == "failed")


def _run_guided(
    api: Api,
    sample: dict,
    *,
    answer_cards: list[dict] | None = None,
    fixture_sha256: str = "",
    collect_checks: bool = False,
) -> dict:
    notebook_id = _create_notebook(api, sample["id"])
    refs = _add_sources(api, notebook_id, sample.get("fixture", "lens-queue-v1"))
    saved = _set_lens(api, notebook_id, sample["lens"])
    status, _started = api.call(
        "POST",
        f"/api/notebooks/{notebook_id}/guided/start",
        {"goal": sample["prompt"], "level": "mainline"},
    )
    if status not in {200, 202}:
        raise RuntimeError(f"guided start failed: {status} {_started}")
    stages: dict[str, dict] = {}
    planned = _wait_guided(api, notebook_id, 360)
    stages["plan"] = _capture_stage("plan", planned)
    if _guided_failed(planned) or "capture_error" in stages["plan"]:
        return _guided_record(sample, notebook_id, refs, saved, stages, status="run_error" if _guided_failed(planned) else "capture_error")
    taught = _guided_action(api, notebook_id, "begin")
    stages["teach"] = _capture_stage("teach", taught)
    if _guided_failed(taught) or "capture_error" in stages["teach"]:
        return _guided_record(sample, notebook_id, refs, saved, stages, status="run_error" if _guided_failed(taught) else "capture_error")
    hinted = _guided_action(api, notebook_id, "hint")
    stages["hint"] = _capture_stage("hint", hinted)
    if _guided_failed(hinted) or "capture_error" in stages["hint"]:
        return _guided_record(sample, notebook_id, refs, saved, stages, status="run_error" if _guided_failed(hinted) else "capture_error")
    session = hinted.get("session") or {}
    decision = select_answer_card(
        session.get("check"),
        answer_cards or [],
        sample_id=sample["id"],
        session_id=str(session.get("id") or ""),
        fixture_sha256=fixture_sha256,
        answer_case=sample.get("answer_case"),
    )
    if collect_checks or decision["status"] != "matched":
        return _guided_record(
            sample, notebook_id, refs, saved, stages,
            status="awaiting_oracle",
            answer_decision=decision,
        )
    graded = _guided_action(api, notebook_id, "answer", decision["card"]["answer_text"])
    stages["grade"] = _capture_stage("grade", graded)
    final_status = "run_error" if _guided_failed(graded) else "capture_error" if "capture_error" in stages["grade"] else "completed"
    return _guided_record(sample, notebook_id, refs, saved, stages, status=final_status, answer_decision=decision)


def _guided_record(
    sample: dict,
    notebook_id: str,
    refs: list[str],
    saved: dict,
    stages: dict[str, dict],
    *,
    status: str,
    answer_decision: dict | None = None,
) -> dict:
    lesson = (((stages.get("teach") or {}).get("view") or {}).get("session") or {}).get("lesson") or {}
    return {
        **sample,
        "notebook_id": notebook_id,
        "session_id": _stage_session(stages, "teach").get("id") or _stage_session(stages, "plan").get("id"),
        "settings_lens": saved.get("lens"),
        "snapshot": _stage_session(stages, "plan").get("preference_snapshot"),
        "stages": stages,
        "status": status,
        "answer_decision": answer_decision,
        "reply": lesson.get("body") or "",
        "refs": refs,
        "trace": None,
        "recipe": f"{RECIPES['guided_plan']} then {RECIPES['guided_phase']}",
    }


def _stage_session(stages: dict[str, dict], name: str) -> dict:
    return ((stages.get(name) or {}).get("view") or {}).get("session") or {}


def _flags(sample: dict, manifest: dict) -> list[str]:
    text = sample.get("reply") or ""
    flags: list[str] = []
    question = next((item for item in _questions(manifest) if item["id"] == sample.get("question_id")), None)
    for phrase in (question or {}).get("forbidden") or []:
        if phrase and phrase in text:
            flags.append(f"forbidden:{phrase}")
    if sample["channel"] == "chat":
        import re

        cites = set(re.findall(r"\[(S\d+\.\d+)\]", text))
        known = set(sample.get("refs") or [])
        unknown = sorted(cites - known)
        if unknown:
            flags.append("bad_citation:" + ",".join(unknown))
        if sample.get("question_id") == "q-gap" and re.search(r"每秒[^。]{0,12}\d+", text):
            flags.append("invented_throughput")
    if sample["channel"] != "chat" and not sample.get("snapshot"):
        flags.append("missing_snapshot")
    if sample["channel"] == "chat" and not sample.get("accepted_snapshot"):
        flags.append("missing_snapshot")
    return flags


def _run_manifest() -> dict:
    from mo_api.tests.evals.lens_eval_quality import fixture_hashes

    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    files = fixture_hashes()
    fixture = hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()
    return {
        "schema_version": 1,
        "prompt_sha256": fixture,
        "fixture_sha256": fixture,
        "code_sha256": code,
        "rubric_sha256": "unset",
        "oracle_sha256": "unset",
    }


def _clean_success(records: list[dict], sample_id: str) -> bool:
    return any(
        record.get("sample_id") == sample_id and record.get("status") == "completed" and not record.get("flags")
        for record in records
    )


def _live(
    base: str,
    out: Path,
    *,
    answer_cards: list[dict] | None = None,
    collect_checks: bool = False,
) -> int:
    _require_isolated(base)
    manifest = _load_manifest()
    out.mkdir(parents=True, exist_ok=True)
    try:
        existing = load_jsonl(out / "samples.jsonl")
    except DamagedRecord as exc:
        print(f"DAMAGED {exc}")
        return 1
    api = Api(base)
    run_manifest = _run_manifest()
    from mo_api.tests.evals.lens_eval_quality import fixture_identity

    for sample in _plan(manifest):
        if _clean_success(existing, sample["id"]):
            print(f"SKIP {sample['id']}", flush=True)
            continue
        started = time.time()
        attempt_id = uuid.uuid4().hex
        api.sample_id = sample["id"]
        api.attempt_id = attempt_id
        try:
            if sample["channel"] == "chat":
                result = _run_chat(api, sample)
            elif sample["channel"] == "studio":
                result = _run_studio(api, sample)
            else:
                result = _run_guided(
                    api, sample,
                    answer_cards=answer_cards,
                    fixture_sha256=fixture_identity(sample.get("fixture", "lens-queue-v1")),
                    collect_checks=collect_checks,
                )
            result["review_hints"] = _flags(result, manifest)
            result["flags"] = list(result.get("flags") or [])
            result["seconds"] = round(time.time() - started, 1)
            result["error"] = None
            if result.get("status") is None:
                result["status"] = "completed"
        except Exception as exc:  # noqa: BLE001 - one sample must not hide the rest
            result = {
                **sample,
                "error": f"{type(exc).__name__}: {exc}"[:300],
                "seconds": round(time.time() - started, 1),
                "flags": ["run_error"],
                "status": "run_error",
                "trace": None,
            }
        result["sample_id"] = sample["id"]
        result["attempt_id"] = attempt_id
        try:
            append_attempt(out, result, run_manifest)
        except ManifestMismatch as exc:
            print(f"MANIFEST_MISMATCH {exc}")
            return 2
        existing.append(result)
        print(f"SAMPLE_DONE {result['id']} error={result.get('error')} flags={result.get('flags')}", flush=True)
    progress = load_jsonl(out / "progress.jsonl")
    summary = summarize_attempts(existing, [item["id"] for item in _plan(manifest)], progress=progress)
    print(json.dumps({"mode": "live", **summary, "fixture_version": manifest["version"]}, ensure_ascii=False))
    return int(summary["exit_code"])


def _summarize_cli(out: Path) -> int:
    try:
        records = load_jsonl(out / "samples.jsonl")
        progress = load_jsonl(out / "progress.jsonl")
    except DamagedRecord as exc:
        print(f"DAMAGED {exc}")
        return 1
    custom = out / "expected-ids.json"
    if custom.exists():
        expected = json.loads(custom.read_text(encoding="utf-8"))
    else:
        expected = [item["id"] for item in _plan(_load_manifest())]
    summary = summarize_attempts(records, expected, progress=progress)
    print(json.dumps(summary, ensure_ascii=False))
    return int(summary["exit_code"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Opt-in lens quality eval. Dry-run makes zero model calls.")
    parser.add_argument("--dry-run", action="store_true", help="Print the frozen plan and file hashes. No model calls.")
    parser.add_argument("--live", action="store_true", help="Run the plan through an isolated API.")
    parser.add_argument("--base-url", default="", help="Isolated API origin, for example http://127.0.0.1:8765")
    parser.add_argument("--out", default="", help="Directory for raw sample jsonl. Required with --live or --summarize.")
    parser.add_argument("--summarize", action="store_true", help="Recompute summary from --out. No model calls.")
    parser.add_argument("--collect-checks", action="store_true", help="With --live, stop Guided before submitting an answer.")
    parser.add_argument("--answer-map", default="", help="With --live, JSON file of pre-approved Guided answer cards.")
    args = parser.parse_args(argv)
    if args.summarize:
        if args.live or not args.out:
            parser.error("--summarize requires --out and does not run --live")
        return _summarize_cli(Path(args.out))
    if args.live:
        if not args.base_url or not args.out:
            parser.error("--live requires --base-url and --out")
        cards = []
        if args.answer_map:
            cards = json.loads(Path(args.answer_map).read_text(encoding="utf-8"))
        return _live(args.base_url, Path(args.out), answer_cards=cards, collect_checks=args.collect_checks)
    if args.collect_checks or args.answer_map:
        parser.error("--collect-checks and --answer-map require --live")
    return _dry_run()


if __name__ == "__main__":
    sys.exit(main())
