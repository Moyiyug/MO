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


def _fixture_files() -> list[Path]:
    return [path for path in sorted(FIXTURE.iterdir()) if path.suffix in {".md", ".py"} and path.name != "check_manifest.py"]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_manifest() -> dict:
    return json.loads((FIXTURE / "manifest.json").read_text(encoding="utf-8"))


def _questions(manifest: dict) -> list[dict]:
    return list(manifest["questions"])


def _plan(manifest: dict) -> list[dict]:
    by_id = {item["id"]: item for item in _questions(manifest)}
    samples: list[dict] = []
    for question_id in CHAT_IDS:
        question = by_id[question_id]
        for lens in LENSES:
            samples.append({"id": f"chat-{question_id}-{lens}", "channel": "chat", "lens": lens, "prompt": question["prompt"], "question_id": question_id})
    for question in _questions(manifest):
        if question["kind"] != "explicit-override":
            continue
        samples.append({
            "id": f"chat-{question['id']}-{question['lens']}",
            "channel": "chat",
            "lens": question["lens"],
            "prompt": question["prompt"],
            "question_id": question["id"],
        })
    for kind in STUDIO_KINDS:
        for lens in LENSES:
            samples.append({"id": f"studio-{kind}-{lens}", "channel": "studio", "lens": lens, "kind": kind, "prompt": kind})
    for lens in LENSES:
        samples.append({"id": f"guided-{lens}", "channel": "guided", "lens": lens, "prompt": "搞懂这个有界队列怎么限制内存，以及 push、pop、run_tick 各自做什么。"})
    return samples


def _dry_run() -> int:
    import runpy

    runpy.run_path(str(FIXTURE / "check_manifest.py"), run_name="__main__")
    manifest = _load_manifest()
    files = {path.name: _sha256(path) for path in _fixture_files()}
    samples = _plan(manifest)
    summary = {
        "mode": "dry-run",
        "model_calls": 0,
        "fixture": manifest["fixture"],
        "fixture_version": manifest["version"],
        "files": files,
        "samples": len(samples),
        "channels": {name: sum(1 for sample in samples if sample["channel"] == name) for name in ("chat", "studio", "guided")},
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

    def call(self, method: str, path: str, body: dict | None = None, timeout: float = 60) -> tuple[int, dict | list | None]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"} if data is not None else {},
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


def _add_sources(api: Api, notebook_id: str) -> list[str]:
    refs: list[str] = []
    for path in _fixture_files():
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


def _wait_chat(api: Api, notebook_id: str, timeout: float) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, body = api.call("GET", f"/api/conversations/{notebook_id}")
        if status == 200 and isinstance(body, dict) and not body.get("active_turn_id"):
            msg_status, messages = api.call("GET", f"/api/conversations/{notebook_id}/messages?limit=20")
            if msg_status == 200 and isinstance(messages, dict):
                items = messages.get("items") or []
                assistant = next((item for item in reversed(items) if item.get("role") == "assistant" and item.get("content")), None)
                user = next((item for item in reversed(items) if item.get("role") == "user"), None)
                if assistant:
                    return {
                        "conversation": body,
                        "user": user,
                        "assistant": assistant,
                        "active_turn_preference_snapshot": body.get("active_turn_preference_snapshot"),
                    }
        time.sleep(2)
    raise TimeoutError(notebook_id)


def _wait_note(api: Api, notebook_id: str, note_id: str, timeout: float) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, notes = api.call("GET", f"/api/notebooks/{notebook_id}/notes")
        if status == 200 and isinstance(notes, list):
            match = next((note for note in notes if note.get("id") == note_id), None)
            if match and match.get("status") in {"ready", "failed"}:
                return match
        time.sleep(3)
    raise TimeoutError(note_id)


def _wait_guided(api: Api, notebook_id: str, timeout: float) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, body = api.call("GET", f"/api/notebooks/{notebook_id}/guided")
        if status == 200 and isinstance(body, dict):
            session = body.get("session") or {}
            if session and not session.get("busy"):
                return body
        time.sleep(2)
    raise TimeoutError(notebook_id)


def _run_chat(api: Api, sample: dict) -> dict:
    notebook_id = _create_notebook(api, sample["id"])
    refs = _add_sources(api, notebook_id)
    saved = _set_lens(api, notebook_id, sample["lens"])
    status, accepted = api.call(
        "POST",
        f"/api/conversations/{notebook_id}/messages",
        {"content": sample["prompt"], "idempotency_key": uuid.uuid4().hex},
    )
    if status not in {200, 202} or not isinstance(accepted, dict):
        raise RuntimeError(f"message rejected: {status} {accepted}")
    finished = _wait_chat(api, notebook_id, 240)
    return {
        **sample,
        "notebook_id": notebook_id,
        "settings_lens": saved.get("lens"),
        "settings_revision": saved.get("revision"),
        "accepted_snapshot": accepted.get("preference_snapshot"),
        "message_snapshot": (finished.get("user") or {}).get("preference_snapshot"),
        "reply": (finished.get("assistant") or {}).get("content") or "",
        "refs": refs,
        "recipe": RECIPES["chat"],
    }


def _run_studio(api: Api, sample: dict) -> dict:
    notebook_id = _create_notebook(api, sample["id"])
    refs = _add_sources(api, notebook_id)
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


def _run_guided(api: Api, sample: dict) -> dict:
    notebook_id = _create_notebook(api, sample["id"])
    refs = _add_sources(api, notebook_id)
    saved = _set_lens(api, notebook_id, sample["lens"])
    status, _started = api.call(
        "POST",
        f"/api/notebooks/{notebook_id}/guided/start",
        {"goal": sample["prompt"], "level": "mainline"},
    )
    if status not in {200, 202}:
        raise RuntimeError(f"guided start failed: {status} {_started}")
    planned = _wait_guided(api, notebook_id, 360)
    taught = _guided_action(api, notebook_id, "begin")
    hinted = _guided_action(api, notebook_id, "hint")
    graded = _guided_action(api, notebook_id, "answer", "满的时候 push 返回 False，调用方自己决定要不要再试。")
    session = graded.get("session") or {}
    return {
        **sample,
        "notebook_id": notebook_id,
        "session_id": session.get("id"),
        "settings_lens": saved.get("lens"),
        "snapshot": session.get("preference_snapshot"),
        "phases": {
            "plan": (planned.get("session") or {}).get("phase"),
            "teach": (taught.get("session") or {}).get("phase"),
            "hint": (hinted.get("session") or {}).get("phase"),
            "grade": session.get("phase"),
        },
        "reply": json.dumps(
            {
                "steps": (planned.get("session") or {}).get("steps"),
                "state": session.get("state"),
                "error": session.get("error"),
            },
            ensure_ascii=False,
        )[:8000],
        "refs": refs,
        "recipe": f"{RECIPES['guided_plan']} then {RECIPES['guided_phase']}",
    }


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


def _live(base: str, out: Path) -> int:
    _require_isolated(base)
    manifest = _load_manifest()
    out.mkdir(parents=True, exist_ok=True)
    sink = out / "samples.jsonl"
    done = set()
    if sink.exists():
        for line in sink.read_text(encoding="utf-8").splitlines():
            if line.strip():
                done.add(json.loads(line)["id"])
    api = Api(base)
    failures = 0
    for sample in _plan(manifest):
        if sample["id"] in done:
            print(f"SKIP {sample['id']}", flush=True)
            continue
        started = time.time()
        try:
            if sample["channel"] == "chat":
                result = _run_chat(api, sample)
            elif sample["channel"] == "studio":
                result = _run_studio(api, sample)
            else:
                result = _run_guided(api, sample)
            result["flags"] = _flags(result, manifest)
            result["seconds"] = round(time.time() - started, 1)
            result["error"] = None
        except Exception as exc:  # noqa: BLE001 - one sample must not hide the rest
            failures += 1
            result = {**sample, "error": f"{type(exc).__name__}: {exc}"[:300], "seconds": round(time.time() - started, 1), "flags": ["run_error"]}
        with sink.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")
        print(f"SAMPLE_DONE {result['id']} error={result.get('error')} flags={result.get('flags')}", flush=True)
    print(json.dumps({"mode": "live", "failures": failures, "out": str(sink), "fixture_version": manifest["version"]}, ensure_ascii=False))
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Opt-in lens quality eval. Dry-run makes zero model calls.")
    parser.add_argument("--dry-run", action="store_true", help="Print the frozen plan and file hashes. No model calls.")
    parser.add_argument("--live", action="store_true", help="Run the plan through an isolated API.")
    parser.add_argument("--base-url", default="", help="Isolated API origin, for example http://127.0.0.1:8765")
    parser.add_argument("--out", default="", help="Directory for raw sample jsonl. Required with --live.")
    args = parser.parse_args(argv)
    if args.live:
        if not args.base_url or not args.out:
            parser.error("--live requires --base-url and --out")
        return _live(args.base_url, Path(args.out))
    return _dry_run()


if __name__ == "__main__":
    sys.exit(main())
