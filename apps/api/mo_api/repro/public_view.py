"""Browser-facing Repro detail. The plan and evidence ledger retain their stored values."""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath, PureWindowsPath

from .persistence import HistoricalRun, clean_text, read_verified_log, redact_preserving_lines, scrub


_ABSOLUTE_PATH = re.compile(
    r'''(?i)\bfile://[^\s"'<>|,;\]\)]+'''
    r'''|["'](?:[A-Za-z]:[\\/]|\\\\|/)[^"'\r\n]+["']'''
    r'''|(?<![\w.:/\\])(?:[A-Za-z]:[\\/]|\\\\|/(?!/))[^\s"'<>|;,\]\)]+'''
)
_TRACEBACK = re.compile(
    r"(?m)^[ \t]*Traceback \(most recent call last\):[^\r\n]*"
    r"(?:\r?\n(?:[ \t]+[^\r\n]*|[\w.]+(?:Error|Exception):[^\r\n]*))*"
)
_FRAME = re.compile(
    r"(?m)^[ \t]*(?:File [\"'].*?, line \d+[^\r\n]*|at .*?:\d+:\d+\)?"
    r"|At [^\r\n]+? char:\d+[^\r\n]*|\+ (?:CategoryInfo|FullyQualifiedErrorId)\s*:[^\r\n]*)[\r\n]*"
)
_STATUS_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
_LOG_LIMIT = 4 * 1024 * 1024


def public_text(text: str) -> str:
    text = _FRAME.sub("", _TRACEBACK.sub("[已隐藏堆栈]", clean_text(text)))
    return _ABSOLUTE_PATH.sub("[已隐藏路径]", text)


def public_log_text(text: str) -> str:
    """Keep original line numbers so observations still locate the measured values."""
    text = clean_text(text, preserve_lines=True)
    text = _TRACEBACK.sub(lambda match: redact_preserving_lines(match[0], "[已隐藏堆栈]"), text)
    text = _FRAME.sub(lambda match: redact_preserving_lines(match[0], "[已隐藏堆栈]"), text)
    return _ABSOLUTE_PATH.sub(lambda match: redact_preserving_lines(match[0], "[已隐藏路径]"), text)


def _command_args(argv: list[str]) -> list[str]:
    safe = []
    for value in scrub(argv):
        if PureWindowsPath(value).is_absolute() or PurePosixPath(value).is_absolute():
            safe.append(PureWindowsPath(value).name or "[已隐藏路径]")
        else:
            safe.append(public_text(value))
    return safe


def _safe_strings(data: dict, keys: tuple[str, ...]) -> dict:
    return {**data, **{key: public_text(data[key]) for key in keys if isinstance(data.get(key), str)}}


def _diagnosis(data: dict) -> dict:
    return {
        **_safe_strings(data, ("cmd", "category")),
        "evidence_lines": [],
        "suggested_fixes": [_safe_strings(fix, ("action", "command", "rollback"))
                            for fix in data.get("suggested_fixes", [])],
    }


def _question(data: dict) -> dict:
    view = _safe_strings(data, ("question", "why", "answer_display"))
    if isinstance(view.get("options"), list):
        view["options"] = [_safe_strings(option, ("label",)) for option in view["options"]]
    return view


def public_run_summary(data: dict) -> dict:
    view = _safe_strings(data, ("title", "error", "summary", "last_text", "report_md"))
    for key in ("env", "preflight"):
        facts = view.get(key)
        if isinstance(facts, dict) and "trusted_uv_aliases" in facts:
            view[key] = {name: value for name, value in facts.items() if name != "trusted_uv_aliases"}
    if "pending_questions" in view:
        view["pending_questions"] = [_question(question) for question in view["pending_questions"]]
    return view


def _observation(data: dict) -> dict:
    return {key: value for key, value in data.items() if key != "text"}


def _object(raw: str) -> dict:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _tool_args(raw: str) -> str:
    args = _object(raw)
    shown = {key: public_text(args[key]) for key in ("description", "purpose", "stage", "name", "path")
             if isinstance(args.get(key), str)}
    if isinstance(args.get("cards"), list):
        shown["cards"] = [{} for _ in args["cards"]]
    return json.dumps(shown, ensure_ascii=False)


def _tool_result(raw: str) -> str:
    result = _object(raw)
    shown = {key: result[key] for key in ("verified", "ok") if type(result.get(key)) is bool}
    outcome = result.get("outcome")
    if isinstance(outcome, str) and _STATUS_CODE.fullmatch(outcome):
        shown["outcome"] = outcome
    if type(result.get("exit_code")) is int:
        shown["exit_code"] = result["exit_code"]
    error = result.get("error")
    if isinstance(error, dict):
        code = error.get("code")
        shown["error"] = {"code": code if isinstance(code, str) and _STATUS_CODE.fullmatch(code) else "TOOL_FAILED"}
    if not result:
        # The internal transcript clips long results. Keep a status visible without echoing the body.
        if verified := re.match(r'^\s*\{\s*"verified"\s*:\s*(true|false)', raw):
            shown["verified"] = verified[1] == "true"
        elif re.match(r'^\s*(?:\{\s*"error"\s*:|error\b|错误)', raw, re.I):
            shown["error"] = {"code": "TOOL_FAILED"}
    return json.dumps(shown, ensure_ascii=False)


def public_approval_detail(detail: dict) -> dict:
    """Persist only reviewable action properties, never raw arguments or environment values."""
    shown = {key: public_text(detail[key]) for key in
             ("command", "cwd", "effect", "url", "path", "purpose", "scope")
             if isinstance(detail.get(key), str)}
    if isinstance(detail.get("argv"), list) and all(isinstance(value, str) for value in detail["argv"]):
        shown["argv"] = _command_args(detail["argv"])
    if isinstance(detail.get("network"), list):
        shown["network"] = [public_text(value) for value in detail["network"] if isinstance(value, str)]
    # Network/write requests carry their object inside args. Preserve only these known properties.
    if isinstance(detail.get("args"), dict):
        shown.update({key: public_text(detail["args"][key]) for key in ("url", "path")
                      if isinstance(detail["args"].get(key), str)})
    return shown


def _timeline_event(event: dict) -> dict:
    view = _safe_strings({key: value for key, value in event.items() if key != "reasoning"},
                         ("note", "reason", "text"))
    if event.get("type") == "approval" and isinstance(event.get("detail"), dict):
        view["detail"] = public_approval_detail(event["detail"])
    if "tool_calls" in view:
        view["tool_calls"] = [{"id": call["id"], "name": call["name"], "args": _tool_args(call.get("args") or "")}
                              for call in view["tool_calls"]]
    if isinstance(view.get("result"), str):
        view["result"] = _tool_result(view["result"])
    return view


def _step_view(step: dict, target: dict | None) -> dict:
    view = _safe_strings(step, ("purpose",))
    if "tail" in view:
        view["tail"] = ""
    argv = view.get("argv")
    if isinstance(argv, list) and all(isinstance(value, str) for value in argv):
        approved = target and argv == target.get("argv") and view.get("cwd", ".") == target.get("cwd", ".")
        if not approved:
            view["argv"] = _command_args(argv)
        view["command"] = json.dumps(view["argv"], ensure_ascii=False)
    elif isinstance(view.get("command"), str):
        view["command"] = public_text(view["command"])
    if view.get("diagnosis"):
        view["diagnosis"] = _diagnosis(view["diagnosis"])
    if "observations" in view:
        view["observations"] = [_observation(obs) for obs in view["observations"]]
    return view


def _live_unavailable_evidence(workspace, steps: list[dict]) -> list[str]:
    unavailable = []
    for step in steps:
        if step.get("status") == "running":
            continue
        logs = step.get("logs") or {}
        streams = {obs.get("stream", "stdout") for obs in step.get("observations", []) if obs.get("log")}
        if step.get("target_checks") and (logs.get("stdout") or {}).get("sha256"):
            streams.add("stdout")
        if "target:test_framework" in (step.get("target_checks") or {}):
            # unittest writes its result to stderr. Both streams are part of
            # framework acceptance, including a missing/deleted stderr log.
            streams.update(("stdout", "stderr"))
        if any(read_verified_log(workspace, step["id"], stream, logs.get(stream, {}), _LOG_LIMIT) is None
               for stream in streams):
            unavailable.append(step["id"])
    return unavailable


def _metric_row(row: dict, unavailable: set[str]) -> dict:
    view = _safe_strings(row, ("metric", "setting", "note"))
    evidence = row.get("evidence")
    if evidence:
        if evidence.get("step_id") in unavailable:
            view.update(ours=None, evidence=None, within_tol=None)
            for key in ("delta", "rel_delta"):
                if key in view:
                    view[key] = None
        else:
            view["evidence"] = _observation(evidence)
    return view


def public_run_view(run, *, verify_live_evidence: bool = False) -> dict:
    data = public_run_summary(run.to_dict(full=True))
    steps = data.get("steps") or []
    unavailable = data.get("unavailable_evidence", [])
    if verify_live_evidence and not isinstance(run, HistoricalRun):
        unavailable = _live_unavailable_evidence(run.workspace, steps)
    if unavailable:
        data["unavailable_evidence"] = unavailable
        data.setdefault("evidence_notice", "部分日志文件已移动、删除或发生变化，已保留原报告和校验摘要。")

    target = (data.get("plan") or {}).get("target")
    data["steps"] = [_step_view(step, target) for step in steps]
    data["diagnoses"] = [_diagnosis(diagnosis) for diagnosis in data.get("diagnoses", [])]
    data["timeline"] = [_timeline_event(event) for event in data.get("timeline", [])]
    data["questions"] = [_question(question) for question in data.get("questions", [])]
    data["fixes"] = [_safe_strings(fix, ("change", "reason", "rollback", "rollback_cmd")) for fix in data.get("fixes", [])]
    missing = set(unavailable)
    data["target_metrics"] = [_metric_row(row, missing) for row in data.get("target_metrics", [])]
    if comparison := data.get("comparison"):
        data["comparison"] = _safe_strings(comparison, ("summary", "scale_note"))
        data["comparison"]["rows"] = [_metric_row(row, missing) for row in comparison.get("rows", [])]
    return data
