"""Bound, single-use choices for long reproduction commands."""

from __future__ import annotations

import json
import uuid
from pathlib import PurePosixPath

from ..kernel.tools.schema import ToolError
from .persistence import canonical_hash, clean_text, scrub


def scale_reason(*, estimated_s: float | None, timeout_s: float, previous_timeout: bool,
                 long_run_s: float) -> str | None:
    if previous_timeout:
        return "previous_timeout"
    if estimated_s is not None and estimated_s >= long_run_s:
        return "estimated_long"
    if timeout_s >= long_run_s:
        return "ceiling_long"
    if estimated_s is not None and estimated_s > timeout_s * 0.9:
        return "estimate_near_ceiling"
    return None


def _command_fingerprint(args) -> str:
    return canonical_hash({"cmd": args.cmd, "argv": args.argv, "env_refs": args.env_refs,
                           "cwd": str(PurePosixPath(args.cwd.replace("\\", "/")))})


def require_scale_choice(run, args, *, long_run_s: float) -> ToolError | None:
    policy = run.execution_policy
    current = policy.get("scale", {})
    plan_hash = run.plan["hash"] if run.plan else None
    command_fingerprint = _command_fingerprint(args)
    same_command = (current.get("plan_hash") == plan_hash
                    and current.get("command_fingerprint") == command_fingerprint)
    if command_fingerprint in policy.get("declined_commands", ()):
        return ToolError("SCALE_DECLINED", "用户未批准这个命令及运行时限",
                         resolution="按用户选择调整实验方案，或保留证据并停止。")
    if any(is_blocking_scale(card) for card in run.pending_questions()):
        return ToolError("ASK_SCALE_FIRST", "等待用户提交当前规模卡。")
    reason = scale_reason(estimated_s=args.estimated_s, timeout_s=args.timeout_s,
                          previous_timeout=bool(policy.get("previous_timeout")), long_run_s=long_run_s)
    if reason is None:
        return None
    binding = {"plan_hash": plan_hash, "command_fingerprint": command_fingerprint, "timeout_s": args.timeout_s}
    same = same_command and current.get("timeout_s") == args.timeout_s
    if same and current.get("choice") == "run" and not current.get("invalidated"):
        return None
    messages = {
        "previous_timeout": "上一次命令已超时，请根据已用时间确认本次规模。",
        "estimated_long": f"本次预计运行 {args.estimated_s or 0:g} 秒，需要确认规模。",
        "ceiling_long": f"本次允许最长运行 {args.timeout_s:g} 秒，需要确认规模。",
        "estimate_near_ceiling": f"预计耗时接近 {args.timeout_s:g} 秒的运行上限，请确认规模。",
    }
    if not run.pending_questions():
        card_id = f"scale-{uuid.uuid4().hex[:12]}"
        policy["scale"] = {**binding, "card_id": card_id, "reason": reason, "choice": None,
                           "retry_count": policy.get("timeouts", 0)}
        display = clean_text(args.cmd) if args.cmd is not None else json.dumps(scrub(args.argv), ensure_ascii=False)
        run.ask([{"id": card_id, "kind": "scale", "topic": "scale_down", "blocking": True,
                  "question": "要以当前规模运行这条命令吗？", "why": messages[reason],
                  "command": display, "remember": "none", "options": [
                      {"value": "run", "label": f"运行这条命令一次，最多 {args.timeout_s:g} 秒"},
                      {"value": "smaller", "label": "先提出更小规模的方案"},
                      {"value": "stop", "label": "停止这个命令并保留诊断"},
                  ]}])
    if run.control is not None:
        run.control.token.cancel("needs_user")
    return ToolError("ASK_SCALE_FIRST", messages[reason], resolution="等待用户提交当前规模卡。")


def is_blocking_scale(card: dict) -> bool:
    return card.get("blocking", True) and (card.get("kind") == "scale" or card.get("topic") == "scale_down")


def scale_answer(run, card: dict, choice: str, event_id: str) -> None:
    current = run.execution_policy.get("scale")
    if current and current["card_id"] == card["id"]:
        current.update(choice=choice, answer_event_id=event_id)
        if choice != "run":
            current["invalidated"] = "not_approved"
            run.execution_policy.setdefault("declined_commands", []).append(current["command_fingerprint"])


def consume_scale_choice(run, args) -> None:
    current = run.execution_policy.get("scale")
    if (current and current.get("choice") == "run" and not current.get("invalidated")
            and current["command_fingerprint"] == _command_fingerprint(args)
            and args.timeout_s <= current["timeout_s"]):
        current["invalidated"] = "used"
        run.execution_policy["previous_timeout"] = False


def record_timeout(run) -> None:
    policy = run.execution_policy
    policy["previous_timeout"] = True
    policy["timeouts"] = policy.get("timeouts", 0) + 1
