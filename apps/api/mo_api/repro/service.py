"""Reproduction planning, approval, execution and durable run history."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from ..kernel.control import TurnControl
from ..kernel.hooks import Event, HookBus
from ..kernel.limits import Limits, LimitTracker, estimate_cost
from ..kernel.loop import AgentLoop
from ..kernel.messages import Usage
from ..kernel.session.model import AgentSession
from ..kernel.session.store import SessionStore
from ..kernel.subscribers import SessionLogger
from ..kernel.tools.builtin.bash import argv_handler, shell_tool
from ..kernel.tools.builtin.files import EDIT_TOOL, GLOB_TOOL, GREP_TOOL, READ_TOOL, WRITE_TOOL
from ..kernel.tools.registry import ToolSet
from ..kernel.tools.schema import ToolContext, ToolError, ToolSpec
from ..models.experiment_design import ExperimentDesign, ExperimentReview
from ..services.experiment_design import design_needs_confirmation
from . import persistence
from .experiment_design import bind_experiment_design
from .flow import STAGE_ZH, VERDICT_ZH, Evidence, Flow
from .tools import repro_tools
from .contracts import ApprovalMode, VerificationTarget
from .verification import command_matches, digest, inside, save_logs, snapshot_sources, target_of

log = logging.getLogger(__name__)
CNY_PER_USD = 7.2

SYSTEM = """You are MO's reproduction engineer: a general coding agent in a sandboxed workspace that holds ONE cloned repository (the workspace root is the repo root). Goal: get the repository's main result running on THIS machine and report honestly what was and was not reproduced.

How you work
- Move through stages with repro_stage: plan → probe → setup → smoke → experiment → compare → report. Each stage returns a skill: follow it. Load extra skills with load_skill when a problem needs one.
- Keep the plan, expected numbers, user-provided facts and known pitfalls in .mo/REPRO.md (create it in the plan stage, update it when facts change).
- Detect, don't ask: use env_probe/repo_plan/dep_resolve/read/grep before asking anything. Ask the user (ask_user, max 3 cards, Chinese) only for what cannot be detected: dataset location or download consent, which experiment to reproduce when several exist, acceptable scale-down, credentials (secret card; you receive only a reference like cred:hf_token and pass it via run_and_verify env_refs), servers or resources only the user has.
- Execute with run_and_verify (installs, smoke tests, experiments) and give each run concrete expectations (exit code, files, regex, metric names). Only verified runs are evidence. Use bash only for quick inspection.
- Use the reviewed Python executable if a plan supplies one. Create an isolated .venv only when needed and with approval. Never install globally, never sudo. Prefer CPU wheels when there is no GPU. To use the approved venv in a planned run, pass its executable explicitly.
- Run scripts from the directory the README runs them from (usually the repo root): many repos use relative data paths like ./data or ../data. Use the cwd argument OR a `cd` in the command, never both. For several seeds keep outputs apart with flags or by redirecting logs (`> runs/seed1.log`), not by cd-ing into new folders.
- On failure: read the diagnosis (or call classify_error), fix the root cause with the smallest change, record every change with fix_log (reason + rollback). Do not loop: after 3 failed attempts at the same error, change strategy or ask the user.
- No GPU: scale down (fewer epochs/steps, data subset, smaller model) and say so; if even that is impossible, conclude blocked and name the hardware needed.
- The user may give you new resources or instructions (a lab server, a mirror, a local dataset path, a different command). Follow them within the sandbox and approvals, and record them with fix_log kind=fact so they persist for this project.
- Large downloads only via fetch_asset (it shows the size and asks the user). If the user refuses an approval, do not work around it.
- Finish with repro_report (verdict + Chinese summary). The orchestrator downgrades verdicts that are not backed by verified evidence. Never claim success in words without evidence.
- All text for the user is in Chinese and concise. Do not paste long logs; cite commands, exit codes and key lines."""

# extension hook: the memory system (next phase) subscribes here; today facts land in
# .mo/REPRO.md and the project's env_snapshot.
MEMORY_HOOKS: list[Callable[[dict], None]] = []


def workspace_root() -> Path | None:
    """Effective root (Windows: user-owned fallback when the configured root cannot be labelled)."""
    from ..kernel.workspace_root import effective_root

    return effective_root()


class ReproError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _now() -> float:
    return time.time()


def research_project_id(experiment_id: str, revision: int) -> str:
    return persistence.canonical_hash({"experiment": experiment_id, "revision": revision})[:12]


def _short(v: Any, n: int = 600) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[:n] + f"…（共 {len(s)} 字）"


def _reviewed_command(target: dict | None, mode: str, pinned: dict | None,
                      approval_mode: ApprovalMode | None) -> dict | None:
    from ..kernel.permissions.tiers import PermissionTable

    if (approval_mode != "review_each" and target and pinned and mode == "reproduce" and not target.get("env_refs")
            and PermissionTable().decide("run_and_verify", "exec", target)[0] == "allow"):
        return {"argv": target["argv"], "cwd": target["cwd"]}
    return None


NUDGE = ("（提醒）你结束了本轮，但既没有调用 repro_report 给出结论，也没有用 ask_user 提问。"
         "需要用户的信息或决定就用 ask_user；否则按已有证据调用 repro_report（证据不足就如实给 blocked/diagnosed/not_reproduced）。")

WRAPUP = ("（提醒）本轮预算已用完。不要再调用其他工具，立刻按已有证据调用 repro_report；没跑通就如实给 "
          "blocked/not_reproduced/diagnosed，并在 next_steps 写清还差什么。")

# Tools whose identical repeat cannot change the outcome unless something was written/run in between.
_MUTATING = {"write", "edit", "run_and_verify", "fix_log", "fetch_asset", "ask_user", "repro_stage"}


def _refused(run: "ReproRun") -> None:
    """After several refused repeats the model is ignoring the hint: end the round and wrap up."""
    run._refusals = getattr(run, "_refusals", 0) + 1
    if run._refusals >= 4 and run.control is not None and run.control.token.reason is None:
        run.control.token.cancel("doom_loop")


_CMD_TOOLS = ("run_and_verify", "bash", "pwsh")
_NOT_COUNTED = ("ASK_SCALE_FIRST", "SCALE_DECLINED", "BACKGROUND_UNSUPPORTED", "CREDENTIAL_MISSING")
_SHELL_SYNTAX = re.compile(r"""[\n\r'"\x60$\\%&|<>^;]""")


def _shell_key(command: str) -> str:
    # Whitespace inside quoted or shell-sensitive arguments is part of the command.
    return command if _SHELL_SYNTAX.search(command) else " ".join(command.split())


def _cmd_key(name: str, args) -> tuple[str, str]:
    """(key, display command) for a command tool. Keyed on what actually runs (cmd + cwd),
    not purpose/timeout wording the model rephrases."""
    cwd = (getattr(args, "cwd", ".") or ".").replace("\\", "/").rstrip("/") or "."
    if name in ("bash", "pwsh"):
        cmd = getattr(args, "command", "") or ""
        return "bash" + json.dumps([_shell_key(cmd), cwd], ensure_ascii=False), cmd
    exp = getattr(args, "expect", None)
    exp = exp.model_dump() if hasattr(exp, "model_dump") else None
    # expect is part of the key: fixing the verifier (regex/metrics) of a run that exited 0 is a
    # new call, not a doom loop (Windows retest2: pygcn exited 0, regex missed, REPEATED_CALL x4).
    command = ["argv", args.argv] if getattr(args, "argv", None) is not None else ["cmd", _shell_key(args.cmd or "")]
    display = args.cmd if args.cmd is not None else json.dumps(args.argv, ensure_ascii=False)
    return "rv" + json.dumps([command, cwd, exp, getattr(args, "env_refs", {})],
                             ensure_ascii=False, sort_keys=True, default=str), display


UNVERIFIED_OK = "UNVERIFIED_SUCCESS"


def _repeated_error(prev: int, last: str) -> ToolError:
    if last.startswith(UNVERIFIED_OK):
        return ToolError("REPEATED_CALL", "这条命令已 %d 次成功退出（exit 0）但验证条件没匹配，再跑结果不会变。%s" % (prev, last),
                         resolution="命令本身没问题：不要重跑，改 expect —— 按 stdout_tail / 日志里的真实格式修正 "
                                    "expect.regex / expect.metrics / expect.files（日志文件用 read 读）。")
    if not last:
        return ToolError("REPEATED_CALL", "这次调用与之前完全相同（已第 %d 次），结果不会变化。" % (prev + 1),
                         resolution="换一种做法、进入下一阶段，或直接调用 repro_report / ask_user。")
    return ToolError("REPEATED_CALL", "这条命令已用相同参数失败 %d 次，再跑结果不会变。%s" % (
        prev, ("上次报错：" + last) if last else ""),
        resolution="换一种做法：先读上次的 stderr / 用 classify_error 查原因，改命令（换参数、换工具，"
                   "例如 Windows 上 uv 失败可试 `uv python find 3.11`、`uv venv .venv -p <已装 python 路径>`、"
                   "`python -m venv .venv`），或用 ask_user 问用户；注意 cwd 参数与命令里的 cd 不要叠加。")


def _failed_step(run: "ReproRun", name: str, cmd: str, code: str, message: str, purpose: str = "") -> None:
    """A command that never produced a process still belongs on the left-side step list, so the
    UI shows the reason / ×N and the stage turns red (Windows retest: 0 steps, stage green)."""
    if "steps" not in run.__dict__:  # bare runs in unit tests
        return
    step = run.begin_step("command" if name == "run_and_verify" else "bash", cmd, purpose)
    run.end_step(step, exit_code=None, verified=False, outcome=code, checks={}, metrics={},
                 tail=f"{code}: {message}"[-1500:], diagnosis=None)


def _guard_repeats(spec: ToolSpec, run: "ReproRun") -> ToolSpec:
    """Refuse the 3rd identical call (same tool + args) with no state change in between (doom loop)."""
    inner = spec.handler

    def skipped(ctx, args, payload: dict) -> dict | None:
        """The kernel refused without running the handler (INFRA_BROKEN / REPEATED_FAILING_CALL).
        Still count it, record a failed step, and on the 3rd identical call answer REPEATED_CALL
        with the *original* last error (Windows retest: three `uv venv -p 3.99` were all
        INFRA_BROKEN, no REPEATED_CALL, no steps)."""
        if spec.name not in _CMD_TOOLS:
            return None
        key, cmd = _cmd_key(spec.name, args)
        err = payload.get("error") or {}
        errs = run.__dict__.setdefault("_repeat_err", {})
        prev = run._repeat.get(key, 0)
        last = errs.get(key) or f"{err.get('code')}: {err.get('message')}"
        run._repeat[key] = prev + 1
        errs.setdefault(key, last[-300:])
        if prev >= 2:
            _refused(run)
            e = _repeated_error(prev, errs[key])
            _failed_step(run, spec.name, cmd, e.code, e.message, (getattr(args, "purpose", "") or getattr(args, "description", "")))
            return e.to_payload()
        _failed_step(run, spec.name, cmd, str(err.get("code")), str(err.get("message") or ""),
                     (getattr(args, "purpose", "") or getattr(args, "description", "")))
        return None

    async def handler(ctx, args):
        if spec.name in _CMD_TOOLS:
            # A run that keeps failing with the exact same command/cwd is a doom loop too. Count
            # raised failures (sandbox runner errors, denials) as well as returned ones: Windows
            # 11 pygcn run looped `uv venv .venv -p 3.11` 10x because only returned payloads were
            # counted. bash only counts raised errors (a non-zero grep is not a doom loop).
            key, cmd = _cmd_key(spec.name, args)
            errs = run.__dict__.setdefault("_repeat_err", {})
            prev = run._repeat.get(key, 0)
            if prev >= 2:
                _refused(run)
                e = _repeated_error(prev, errs.get(key, ""))
                _failed_step(run, spec.name, cmd, e.code, e.message, (getattr(args, "purpose", "") or getattr(args, "description", "")))
                raise e
            for k in [k for k in run._repeat if not k.startswith("rv")]:
                del run._repeat[k]
            try:
                if run.lease_owner and not persistence.heartbeat(run.id, run.lease_owner):
                    raise ToolError("RUN_INTERRUPTED", "执行权已失效，请检查历史并生成恢复计划")
                environment_intact = getattr(run, "approved_environment_intact", None)
                target = target_of(run) if spec.name == "run_and_verify" and environment_intact else None
                if target and command_matches(target, args.cmd, args.argv, args.cwd):
                    if not await asyncio.to_thread(environment_intact):
                        code, message = "APPROVED_ENV_CHANGED", "已批准的工作区环境已变化，请重新修订并审批"
                        _failed_step(run, spec.name, cmd, code, message, args.purpose)
                        raise ToolError(code, message)
                out = await inner(ctx, args)
            except (asyncio.CancelledError, KeyboardInterrupt):
                raise
            except BaseException as exc:  # ToolError *and* crashes (NotImplementedError on Windows) count
                code = getattr(exc, "code", None)
                if code not in _NOT_COUNTED and type(exc).__name__ != "Cancelled":
                    run._repeat[key] = prev + 1
                    errs[key] = (f"{code}: {getattr(exc, 'message', exc)}" if code
                                 else f"{type(exc).__name__}: {exc}")[-300:]
                    if spec.name in ("bash", "pwsh"):  # run_and_verify closes its own step
                        from ..kernel.loop import infra_error

                        msg = getattr(exc, "message", None) or (infra_error(exc).message if isinstance(exc, Exception)
                                                                 else type(exc).__name__)
                        _failed_step(run, spec.name, cmd, code or type(exc).__name__, msg, getattr(args, "description", ""))
                raise
            if spec.name in ("bash", "pwsh"):  # identical successful reads still refuse on the 3rd call
                run._repeat[key] = prev + 1
                errs.pop(key, None)
                return out
            if isinstance(out, dict) and out.get("outcome") == "cancelled":
                return out
            ok = bool(out.get("verified")) if isinstance(out, dict) else '"verified": true' in str(out)
            run._repeat[key] = 0 if ok else prev + 1
            if not ok and isinstance(out, dict):
                if out.get("unverified_success"):
                    bad = [k for k, v in (out.get("checks") or {}).items() if not v]
                    errs[key] = f"{UNVERIFIED_OK}: 未通过的检查 {bad}（不是命令报错）"
                else:
                    errs[key] = ((out.get("stderr_tail") or out.get("stdout_tail") or "").strip()[-300:])
            return out
        if spec.name in _MUTATING:
            run._repeat.clear()
        else:
            key = spec.name + json.dumps(args.model_dump(), sort_keys=True, ensure_ascii=False, default=str)
            n = run._repeat.get(key, 0) + 1
            run._repeat[key] = n
            if n >= 3:
                _refused(run)
                raise ToolError("REPEATED_CALL", "这次调用与之前完全相同（已第 %d 次），结果不会变化。" % n,
                                resolution="换一种做法、进入下一阶段，或直接调用 repro_report / ask_user。")
        return await inner(ctx, args)

    return replace(spec, handler=handler, skipped=skipped)


@dataclass
class ReproRun:
    id: str
    project_id: str
    title: str
    repo_url: str
    paper_ref: str | None
    notes: str
    workspace: Path
    mode: str = "reproduce"
    notebook_id: str | None = None
    status: str = "pending"
    flow: Flow = field(default_factory=Flow)
    session: AgentSession | None = None
    hooks: HookBus | None = None
    gate: Any = None
    control: TurnControl | None = None
    task: asyncio.Task | None = None
    usage: Usage = field(default_factory=Usage)
    requests: int = 0
    rounds: int = 0
    question_rounds: int = 0
    steps: list[dict] = field(default_factory=list)
    timeline: list[dict] = field(default_factory=list)
    questions: list[dict] = field(default_factory=list)  # every card ever asked (with answer)
    fixes: list[dict] = field(default_factory=list)
    diagnoses: list[dict] = field(default_factory=list)
    recovery_attempts: list[dict] = field(default_factory=list)
    recovery_state: dict | None = None
    dependency_verification: dict | None = None
    artifacts: list[dict] = field(default_factory=list)
    env: dict = field(default_factory=dict)
    cuda: str | None = None
    comparison: dict | None = None
    verification_target: dict | None = None
    target_source_hashes: dict[str, str] = field(default_factory=dict)
    verification: dict = field(default_factory=dict)
    research_result: dict | None = None
    verdict: str | None = None
    summary: str | None = None
    report_md: str | None = None
    report_version: int | None = None
    last_text: str | None = None
    stop: str | None = None
    error: str | None = None
    error_code: str | None = None
    attempt: int = 1
    workspace_attempt: int = 1
    plan: dict | None = None
    preflight: dict | None = None
    lease_owner: str | None = None
    _legacy_persisted: bool = False
    checkpoint: str = "created"
    approved_source_intact: Callable[[], bool] | None = None
    approved_environment_intact: Callable[[], bool] | None = None
    source_changes: dict | None = None
    started: float = field(default_factory=_now)
    finished: float | None = None
    active_s: float = 0.0
    execution_policy: dict = field(default_factory=dict)
    _round_started_at: float | None = None
    _cancel_requested: bool = False
    _seq: int = 0
    _call_names: dict = field(default_factory=dict)
    _repeat: dict = field(default_factory=dict)
    _repeat_err: dict = field(default_factory=dict)
    _model_retries: int = 0

    def start_timer(self) -> None:
        self._round_started_at = time.monotonic()

    def settle_timer(self) -> None:
        if self._round_started_at is not None:
            self.active_s += time.monotonic() - self._round_started_at
            self._round_started_at = None

    def check_scale_choice(self, args):
        from .execution_policy import require_scale_choice
        from .tools import LONG_RUN_S

        return require_scale_choice(self, args, long_run_s=LONG_RUN_S)

    # ---- tool callbacks ------------------------------------------------------------
    def on_stage(self, stage: str, note: str) -> None:
        self.timeline.append({"type": "stage", "stage": stage, "stage_zh": STAGE_ZH[stage], "note": note, "ts": _now()})
        self._db_run()

    def on_probe(self, facts: dict) -> None:
        self.env = facts
        gpus = facts.get("gpu")
        if gpus is not None:
            self.flow.has_gpu = bool(gpus)
            self.cuda = gpus[0].get("cuda") if gpus else None
        self._db_project(env_snapshot=facts)
        self._db_run()

    def on_diagnosis(self, res: dict, cmd: str) -> None:
        self.diagnoses.append({**res, "cmd": cmd, "ts": _now(), "stage": self.flow.stage})

    def begin_step(self, kind: str, command: str, purpose: str = "") -> dict:
        self._seq += 1
        step = {"id": uuid.uuid4().hex[:12], "seq": self._seq, "stage": self.flow.stage, "kind": kind,
                "command": command, "purpose": purpose, "status": "running", "started": _now(),
                "last_output_at": None}
        self.steps.append(step)
        self._db_run()
        return step

    def end_step(self, step: dict, *, exit_code, verified, outcome, checks, metrics, tail, diagnosis) -> None:
        step.update(exit_code=exit_code, verified=verified, outcome=outcome, checks=checks, metrics=metrics,
                    tail=tail, finished=_now(), status="verified" if verified else "failed")
        if diagnosis:
            step["diagnosis"] = {k: diagnosis.get(k) for k in ("category", "confidence", "evidence_lines", "suggested_fixes")}
            self.diagnoses.append({**step["diagnosis"], "cmd": step["command"], "ts": _now(), "stage": step["stage"],
                                   "auto": True})
        self._db_step(step)
        self._db_run()

    def ask(self, cards: list[dict]) -> None:
        self.question_rounds += 1
        for c in cards:
            self.questions.append({**c, "round": self.question_rounds, "asked_at": _now(), "answer": None})
        self.settle_timer()
        self.status = "needs_user"
        self._db_question(cards)

    def pending_questions(self) -> list[dict]:
        return [q for q in self.questions if q["answer"] is None and q["round"] == self.question_rounds]

    def log_fix(self, entry: dict) -> dict:
        e = {**entry, "id": uuid.uuid4().hex[:8], "stage": self.flow.stage, "ts": _now()}
        self.fixes.append(e)
        if entry.get("kind") == "fact":
            self._remember({"scope": "project", "project_id": self.project_id, "content": entry["change"],
                            "source": "agent"})
        self._db_misc("fix", e)
        return e

    def add_artifact(self, kind: str, path: str, sha: str | None, size: int | None) -> None:
        self.artifacts.append({"kind": kind, "path": path, "sha256": sha, "size_bytes": size})
        try:
            from sqlmodel import Session

            from ..storage.db import get_engine
            from ..storage.repro_memory_tables import ReproArtifactTable

            with Session(get_engine()) as s:
                s.add(ReproArtifactTable(id=uuid.uuid4().hex, run_id=self.id, kind=kind, path=path, sha256=sha,
                                         size_bytes=size))
                s.commit()
        except Exception:  # noqa: BLE001
            log.debug("artifact persist failed", exc_info=True)

    def note_event(self, kind: str, text: str) -> None:
        self.timeline.append({"type": "note", "kind": kind, "text": text, "ts": _now()})

    def persist_event(self, kind: str, payload: dict) -> None:
        self._db_misc(kind, payload)

    async def paper_claims(self, hint: str) -> tuple[list[dict], str | None]:
        from .paper_bridge import paper_claims

        return await paper_claims(self, hint)

    @property
    def report_path(self) -> str:
        return ".mo/report.md" if self.attempt == 1 else f".mo/report-{self.id}.md"

    @property
    def can_revise_environment(self) -> bool:
        from .environment import candidate_path

        return bool(self.plan and self.mode == "reproduce" and self.status in persistence.ENVIRONMENT_REVISION_STATES
                    and self.task is not None and self.task.done() and candidate_path(self.workspace))

    def finish(self, verdict: str, summary: str, next_steps: list[str], downgrade: str | None,
               *, write_file: bool = True) -> str:
        self.verdict, self.summary = verdict, summary
        self.flow.verdict = verdict
        md = persistence.clean_text(self.render_report(next_steps, downgrade))
        self.report_md = md
        if write_file:
            path = inside(self.workspace, self.report_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(md, encoding="utf-8", newline="\n")
            self.add_artifact("report", self.report_path, digest(path), len(md.encode()))
        self._db_run()
        return md

    def render_report(self, next_steps: list[str], downgrade: str | None) -> str:
        from .compare import command_summary, target_metric_rows

        o = self.env.get("os", {})
        verdict_label = VERDICT_ZH.get(self.verdict or "", self.verdict)
        if self.verification.get("target_verified"):
            verdict_label = {"readme_example": "示例已验证", "test_suite": "目标测试已验证"}.get(
                (self.verification_target or {}).get("kind"), verdict_label)
        environment = (self.plan or {}).get("environment") or {}
        python = environment.get("python")
        interpreter = ([f"- 解释器：Python {python['version']}（工作区虚拟环境）"
                        if environment.get("workspace_venv") else f"- 解释器：Python {python['version']}"]
                       if python else [])
        review = (self.plan or {}).get("experiment_review") or {}
        design_status = {"blocked": "条件冲突", "needs_information": "还需确认",
                         "conditionally_consistent": "已核对已知条件"}.get(review.get("status"), "未核对实验设计")
        design_issues = [f"- {issue['message']}" for issue in review.get("issues", [])]
        lines = [f"# 复现报告：{self.title}", "",
                 f"- 仓库：{self.repo_url}", f"- 论文：{self.paper_ref or '未提供'}",
                 f"- 结论：**{verdict_label}**" +
                 (f"（模型声称更高，编排器依据证据降级：{downgrade}）" if downgrade else ""),
                 f"- 平台：{o.get('system', '?')} {o.get('arch', '')}；GPU：{self.env.get('gpu_summary', '未探测')}",
                 *interpreter,
                 "", "## 实验设计检查", "", design_status, *design_issues,
                 "", "## 验收范围", "",
                 (f"{self.verification_target['description']}（{self.verification_target['kind']}）；"
                  f"来源：{self.verification_target['source_ref']}。结论仅适用于此目标，不代表论文完整复现。"
                  if self.verification_target else "未固定验收目标；本次只能记录执行与局部验证，不能判定完整复现。"),
                 self.verification.get("reason") or "",
                 "", "## 结论摘要", "", self.summary or "", "", "## 验证过的步骤", "",
                 "| # | 阶段 | 命令 | 退出码 | 进程结果 | 验证 |", "|---|---|---|---|---|---|"]
        for s in self.steps:
            cmd = command_summary(s).replace("|", "\\|").replace("`", "'")
            lines.append(f"| {s['seq']} | {STAGE_ZH.get(s['stage'], s['stage'])} | `{cmd}` | {s.get('exit_code')} | {s.get('outcome') or '未记录'} | "
                         f"{'✅' if s.get('verified') else '❌'} |")
        target_rows = target_metric_rows(self.verification_target, self.steps)
        if target_rows:
            lines += ["", "## 目标指标", "", "| 指标 | 预期值 | 实测值 | 单位 | 执行步骤 | 日志行 |", "|---|---|---|---|---|---|"]
            for row in target_rows:
                obs = row["evidence"]
                location = f"`{obs['step_id']}` | `{obs['log']['path']}:{obs['line']}`" if obs else "未获得 | 未获得"
                unit = row["unit"]
                if obs and obs.get("unit") and obs["unit"] != unit:
                    unit = f"{unit}（实测 {obs['unit']}）"
                lines.append(f"| {row['metric']} | {row['paper']} | {row['ours'] if obs else '未获得'} | {unit} | {location} |")
        measured = [o for step in self.steps if not step.get("target_checks") for o in step.get("observations", [])]
        if measured:
            lines += ["", "## 其他实测证据", "", "| 指标 | 实测值 | 单位 | 执行步骤 | 日志行 |", "|---|---|---|---|---|"]
            for obs in measured:
                lines.append(f"| {obs['metric']} | {obs['value']} | {obs['unit']} | `{obs['step_id']}` | "
                             f"`{obs['log']['path']}:{obs['line']}` |")
        if self.fixes:
            lines += ["", "## 问题与修改", ""]
            for f in self.fixes:
                lines.append(f"- [{f['kind']}] {f['change']}" + (f"（原因：{f['reason']}）" if f.get("reason") else "") +
                             (f"；回滚：`{f['rollback_cmd']}`" if f.get("rollback_cmd") else ""))
        if self.comparison:
            lines += ["", "## 与论文/README 数值对照", "", "| 指标 | 参考值 | 实测值 | 偏差 | 容差内 |", "|---|---|---|---|---|"]
            for r in self.comparison.get("rows", []):
                paper, ours, delta = (r[key] if r.get(key) is not None else "—" for key in ("paper", "ours", "delta"))
                lines.append(f"| {r['metric']} | {paper} | {ours} | {delta} | "
                             f"{'—' if r.get('within_tol') is None else ('是' if r['within_tol'] else '否')} |")
            if self.comparison.get("scale_note"):
                lines.append(f"\n> 缩小规模：{self.comparison['scale_note']}（数值不可与论文直接对比）")
        answered = [q for q in self.questions if q.get("answer") is not None]
        if answered:
            lines += ["", "## 用户补充的信息", ""]
            for q in answered:
                lines.append(f"- {q['question']} → {q.get('answer_display', q['answer'])}")
        lines += ["", "## 未完成 / 下一步", ""] + ([f"- {n}" for n in next_steps] or ["- 无"])
        lines += ["", f"_由 MO 复现工作台生成；共 {self.rounds} 轮、{len(self.steps)} 个执行步骤、"
                      f"{self.question_rounds} 轮用户提问。_"]
        return "\n".join(lines) + "\n"

    def _remember(self, item: dict) -> None:
        for hook in MEMORY_HOOKS:
            try:
                hook(item)
            except Exception:  # noqa: BLE001
                log.debug("memory hook failed", exc_info=True)
        self._db_memory(item)
        try:  # durable project facts travel with the workspace
            path = self.workspace / ".mo" / "facts.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(f"- {item['content']}\n")
        except OSError:
            pass

    # ---- view ----------------------------------------------------------------------
    def cost_usd(self) -> float:
        return round(estimate_cost(self.usage), 6)

    def to_dict(self, full: bool = False) -> dict:
        from datetime import datetime, timezone

        from .compare import target_metric_rows

        hit, miss = self.usage.cache_hit_tokens, self.usage.cache_miss_tokens
        timer_running = self._round_started_at is not None and self.status == "running"
        elapsed = time.monotonic() - self._round_started_at if timer_running else 0
        d = {"id": self.id, "project_id": self.project_id, "title": self.title, "repo_url": self.repo_url,
             "paper_ref": self.paper_ref, "mode": self.mode, "status": self.status, "stage": self.flow.stage,
             "stage_zh": STAGE_ZH.get(self.flow.stage), "visited": self.flow.visited, "verdict": self.verdict,
             "verdict_zh": VERDICT_ZH.get(self.verdict or ""), "rounds": self.rounds,
             "question_rounds": self.question_rounds, "started": self.started, "finished": self.finished,
             "active_s": round(self.active_s + elapsed, 1), "session_id": self.session.id if self.session else None,
             "timer_running": timer_running, "observed_at": datetime.now(timezone.utc).isoformat(),
             "usage": {"prompt": self.usage.prompt_tokens, "completion": self.usage.completion_tokens,
                       "cache_hit": hit, "cache_miss": miss, "requests": self.requests,
                       "cache_hit_rate": round(hit / (hit + miss), 4) if hit + miss else None},
             "cost_usd": self.cost_usd(), "cost_cny": round(self.cost_usd() * CNY_PER_USD, 4),
             "pending_questions": self.pending_questions() if self.status == "needs_user" else [],
             "error": self.error, "error_code": self.error_code,
             "stop": self.stop,
             "last_text": self.last_text, "attempt": self.attempt, "readonly": False,
             "can_revise_environment": self.can_revise_environment, "recovery_state": self.recovery_state,
             "verification_target": self.verification_target, "verification": self.verification,
             "plan": self.plan,
             "can_recover": bool(self.plan and self.status in persistence.RECOVERY_STATES
                                 and (self.task is None or self.task.done()))}
        if full:
            d.update(steps=[step.copy() for step in self.steps], timeline=self.timeline[-400:],
                     questions=self.questions, fixes=self.fixes, diagnoses=self.diagnoses[-20:],
                     recovery_attempts=self.recovery_attempts, dependency_verification=self.dependency_verification,
                     artifacts=self.artifacts, env=self.env, comparison=self.comparison, summary=self.summary,
                     target_metrics=target_metric_rows(self.verification_target, self.steps),
                     report_md=self.report_md, report_version=self.report_version, loaded_skills=self.flow.loaded_skills,
                     preflight=self.preflight, source_changes=self.source_changes)
            if self.research_result is not None:
                d["research_result"] = self.research_result
        return d

    # ---- persistence (best effort; never breaks the run) ------------------------------
    def _db(self, fn) -> bool:
        try:
            from sqlmodel import Session

            from ..storage.db import get_engine

            with Session(get_engine()) as s:
                fn(s)
                s.commit()
            return True
        except Exception:  # noqa: BLE001
            log.debug("repro persist failed", exc_info=True)
            return False

    def _db_memory(self, item: dict) -> None:
        """Remembered answer → long-term memory (project fact / user preference), deduped + audited."""
        from ..memory.service import get_memory_service

        scope = item.get("scope") or "project"
        content = str(item.get("content") or "").strip()
        if not content:
            return
        try:
            get_memory_service().remember(content, scope="user" if scope == "user" else "project",
                                          scope_id=self.project_id, kind="preference" if scope == "user" else "fact",
                                          actor="user", source_ref=f"repro_run:{self.id}")
        except Exception:  # noqa: BLE001 - secrets/empty are refused; never breaks the run
            log.debug("memory write skipped", exc_info=True)

    def _db_project(self, **fields_) -> None:
        from datetime import datetime, timezone

        from ..storage.repro_memory_tables import ReproProjectTable

        def fn(s):
            row = s.get(ReproProjectTable, self.project_id)
            if row is not None:
                for k, v in fields_.items():
                    setattr(row, k, v)
                row.updated_at = datetime.now(timezone.utc)
                s.add(row)
        self._db(fn)

    def _db_run(self) -> None:
        self._db(lambda session: persistence.write(session, self))

    def _db_step(self, step: dict) -> None:
        from datetime import datetime, timezone

        from ..storage.repro_memory_tables import ReproStepTable

        def fn(s):
            if self.lease_owner and not persistence.touch_owner(s, self.id, self.lease_owner):
                return
            s.merge(ReproStepTable(id=step["id"], run_id=self.id, seq=step["seq"], stage=step["stage"], kind=step["kind"],
                                   command=persistence.scrub(step.get("command")), exit_code=step.get("exit_code"),
                                   outcome=step.get("status"),
                                   evidence=persistence.scrub({
                                       k: step.get(k) for k in ("checks", "metrics", "diagnosis", "purpose",
                                                                "observations", "logs", "target_checks", "cwd", "argv")}),
                                   started_at=datetime.fromtimestamp(step["started"], timezone.utc),
                                   finished_at=datetime.fromtimestamp(step.get("finished") or _now(), timezone.utc)))
        self._db(fn)

    def _db_misc(self, kind: str, payload: dict) -> None:
        self._seq += 1
        self._db_step({"id": uuid.uuid4().hex[:12], "seq": self._seq, "stage": self.flow.stage, "kind": kind,
                       "command": None, "status": kind, "started": _now(), "checks": payload})

    def _db_question(self, cards: list[dict]) -> None:
        self._db_misc("question", {"cards": cards})
        self._db_run()


class ReproService:
    def __init__(self) -> None:
        self.runs: dict[str, ReproRun] = {}
        self._source_store = None

    def sources(self):
        from .sources import SourceStore

        root = workspace_root()
        if root is None:
            raise ReproError("WORKSPACE_ROOT_UNSET", "未配置复现工作区")
        storage = root / ".repro-sources"
        if self._source_store is None or self._source_store.root != storage.resolve():
            self._source_store = SourceStore(storage)
        return self._source_store

    async def create_planned(self, source_id: str, *, paper_ref: str | None = None, notes: str = "",
                             mode: str = "reproduce", notebook_id: str | None = None,
                             verification_target: dict | None = None,
                             experiment_design: ExperimentDesign | None = None,
                             approval_mode: ApprovalMode | None = None, propose_minimum: bool = False,
                             research_study: dict | None = None,
                             creation_key: str | None = None) -> ReproRun | persistence.HistoricalRun:
        root = workspace_root()
        source_store = self.sources()
        project_id, run_id = uuid.uuid4().hex[:12], uuid.uuid4().hex[:12]
        if creation_key is not None:
            project_id = run_id = hashlib.sha256(creation_key.encode()).hexdigest()[:12]
            if existing := persistence.get(run_id):
                return existing
        if research_study is not None:
            project_id = research_project_id(research_study["experiment_id"], research_study["revision"])
            run_id = project_id
            if existing := persistence.get(run_id):
                return existing
        if mode not in ("reproduce", "diagnose"):
            raise ReproError("BAD_MODE", "请选择复现或诊断")
        if approval_mode == "reviewed_plan" and (mode != "reproduce" or verification_target is None):
            raise ReproError("BAD_APPROVAL_MODE", "随计划审批需要复现模式和固定验收目标。")
        if propose_minimum and (mode != "reproduce" or verification_target is not None or approval_mode is not None):
            raise ReproError("BAD_APPROVAL_MODE", "自动提议适用于尚未指定验收目标和审批方式的复现。")
        source = await asyncio.to_thread(source_store.get, source_id)
        assert root is not None
        title = persistence.clean_text(source.get("display_name") or "已导入源快照")
        run = ReproRun(run_id, project_id, title, source.get("repo_url") or f"source:{source_id}",
                       persistence.scrub(paper_ref), persistence.clean_text(notes), root / f"repro-{project_id}",
                       mode=mode, notebook_id=notebook_id, status="awaiting_approval")
        await asyncio.to_thread(self._prepare_plan, run, source_store, source, verification_target,
                                experiment_design, approval_mode, propose_minimum=propose_minimum,
                                research_study=research_study)
        try:
            self._db_create(run)
        except Exception:
            if (research_study or creation_key) and (existing := persistence.get(run_id)):
                return existing
            raise
        self.runs[run.id] = run
        return run

    @staticmethod
    def _prepare_plan(run: ReproRun, source_store, source: dict, target_value: dict | None,
                      experiment_design: ExperimentDesign | None = None,
                      approval_mode: ApprovalMode | None = None, *, propose_minimum: bool = False,
                      research_study: dict | None = None) -> None:
        from .planner import plan, resolve
        from .probe import probe

        source_id = source["source_id"]
        with tempfile.TemporaryDirectory(prefix=".repro-plan-", dir=run.workspace.parent) as scratch:
            checkout = Path(scratch) / "source"
            source_store.copy_to(source_id, checkout)
            facts = probe(str(run.workspace.parent), ["python"]) if research_study else probe(str(run.workspace.parent))
            os_name = facts.get("os", {}).get("system", "linux")
            candidates = [p for p in facts.get("python", []) if p.get("version")]
            optional_dependencies = (research_study or {}).get("assessment", {}).get("dependency_versions", {})
            if optional_dependencies:
                # Availability is reviewed in the API interpreter. Bind that same interpreter
                # instead of picking a different available host Python with unknown packages.
                candidates = [p for p in candidates if os.path.normcase(p["path"]) == os.path.normcase(sys.executable)]
            dependencies = resolve(checkout, python=None, os_name=os_name, has_gpu=bool(facts.get("gpu")),
                                   python_candidates=candidates)
            static = plan(checkout)
            proposal = None
            if propose_minimum:
                from .minimum_validation import propose

                proposal, target_value = propose(checkout, static["project_dir"])
                if target_value is not None:
                    if persistence.scrub(target_value) != target_value:
                        proposal = {"status": "needs_input", "inputs": [], "reason": "示例包含疑似敏感参数，请提供可公开审阅的验证条件。"}
                        target_value = None
                    else:
                        approval_mode = "reviewed_plan"
            selected = dependencies.get("selected_python")
            pinned = None
            if selected and selected.get("sha256") and selected.get("canonical_path"):
                pinned = {"executable": selected["path"], "canonical_path": selected["canonical_path"],
                          "version": selected["version"], "sha256": selected["sha256"]}
                if selected.get("base_sha256") and selected.get("base_canonical_path") != selected["canonical_path"]:
                    pinned["base"] = {"path": selected["base_path"], "canonical_path": selected["base_canonical_path"],
                                      "sha256": selected["base_sha256"]}
            target = None
            source_hashes = {}
            if target_value is not None:
                try:
                    target = VerificationTarget.model_validate(target_value).model_dump()
                    if persistence.scrub(target) != target:
                        raise ValueError("sensitive command or target")
                    if target["argv"] is None:
                        raise ValueError("shell")
                    program = target["argv"][0]
                    alias = Path(program).name.casefold() in {"python", "python.exe", "python3", "python3.exe", "py", "py.exe"}
                    if (not pinned or program != pinned["executable"]) and (not alias or Path(program).name != program):
                        raise ValueError("interpreter")
                    if pinned:
                        target["argv"][0] = pinned["executable"]
                    for path in [*target["source_files"], target["cwd"]]:
                        if Path(path).is_absolute() or ".." in Path(path).parts:
                            raise ValueError("relative path")
                    if not inside(checkout, target["cwd"]).is_dir():
                        raise ValueError("cwd")
                    reviewed = replace(run, workspace=checkout, verification_target=target)
                    source_hashes = snapshot_sources(reviewed)
                except (OSError, ValueError, ToolError) as exc:
                    raise ReproError("BAD_VERIFICATION_TARGET",
                                     "请提供工作区内的来源文件、工作目录及使用已探测 Python 的参数数组") from exc
            run.preflight = persistence.scrub(facts)
            run.env = run.preflight
            run.flow = Flow(mode=run.mode, os_name=os_name, has_gpu=bool(facts.get("gpu")))
            run.flow.enter("plan")
            run.verification_target = target
            run.target_source_hashes = source_hashes
            blockers = [] if pinned or run.mode == "diagnose" else ["当前没有符合要求且可执行的 Python 解释器"]
            if proposal and proposal["status"] == "needs_input":
                blockers.append(proposal["reason"])
            plan_body = persistence.scrub({
                "version": 1, "source_id": source_id, "source_manifest_hash": source["manifest_hash"],
                "source_commit": source.get("commit"), "mode": run.mode, "notes": run.notes,
                "notebook_id": run.notebook_id, "paper_ref": run.paper_ref,
                "environment": {"python": pinned, "python_requirement": dependencies.get("python_wanted"),
                                "dependencies": dependencies.get("environment") or dependencies,
                                "os": facts.get("os"), "profile": dependencies.get("profile"),
                                "unsupported": dependencies.get("unsupported")},
                "repository": {**{k: static[k] for k in ("readme", "deps_files", "entrypoints", "readme_commands",
                                                        "open_questions", "gpu_mentions") if k in static},
                               "gpu_support": dependencies.get("gpu_support", "unknown")},
                "target": target, "target_source_hashes": source_hashes,
                "authorization": {
                    **({"approval_mode": approval_mode} if approval_mode else {}),
                    "approved_command": _reviewed_command(target, run.mode, pinned, approval_mode),
                    "additional_commands_require_approval": True, "installation_requires_approval": True,
                    "download_requires_approval": True, "agent_scope": "workspace-write" if run.mode == "reproduce" else "read-only",
                    "credentials_require_approval": True,
                    "model_cost_limit_usd_per_round": 0.12 if run.mode == "diagnose" else 0.40,
                },
                **({"minimum_validation": proposal} if proposal else {}),
                "blockers": blockers,
            })
            if experiment_design is not None:
                design_body = experiment_design.model_dump(mode="json")
                if persistence.scrub(design_body) != design_body:
                    raise ReproError("BAD_EXPERIMENT_DESIGN", "请移除实验条件中的凭据或敏感参数。")
                bind_experiment_design(plan_body, source, experiment_design, source_store=source_store)
            if research_study is not None:
                from .research_execution import COMMAND_SECONDS, PREFLIGHT_SECONDS

                plan_body["research_study"] = research_study
                plan_body["authorization"].update(command_seconds=COMMAND_SECONDS, preflight_seconds=PREFLIGHT_SECONDS)
                if optional_dependencies and not pinned:
                    plan_body["blockers"].append("无法绑定已审阅的 MABWiser 解释器。可改用参考实现。")
                if pinned and not plan_body["authorization"]["approved_command"]:
                    plan_body["blockers"].append("当前环境无法将已审阅的命令绑定到审批。")
            run.plan = {**plan_body, "hash": persistence.canonical_hash(plan_body)}

    def _planned_run(self, run_id: str, version: int, plan_hash: str) -> ReproRun:
        existing = self.get(run_id)
        self._require_compatible_history(existing)
        data = existing.to_dict(full=True)
        plan = data.get("plan")
        if (not plan or plan["version"] != version or plan["hash"] != plan_hash
                or persistence.canonical_hash({k: v for k, v in plan.items() if k != "hash"}) != plan_hash):
            raise ReproError("PLAN_MISMATCH", "计划已变更，请重新打开并核对计划")
        if isinstance(existing, ReproRun):
            return existing
        if data["status"] not in {"awaiting_approval", "approved"} or existing.workspace is None:
            raise ReproError("RUN_BUSY", "该计划已经启动或结束")
        return self._restore_planned(existing)

    @staticmethod
    def _require_compatible_history(existing: ReproRun | persistence.HistoricalRun | None) -> None:
        if (isinstance(existing, persistence.HistoricalRun)
                and existing.snapshot.get("error_code") == persistence.EXECUTION_POLICY_UNSUPPORTED):
            raise ReproError(persistence.EXECUTION_POLICY_UNSUPPORTED, persistence.EXECUTION_POLICY_UNSUPPORTED_MESSAGE)

    @staticmethod
    def _restore_planned(existing: persistence.HistoricalRun) -> ReproRun:
        data = existing.snapshot
        plan = data["plan"]
        run = ReproRun(data["id"], data["project_id"], data["title"], data["repo_url"], data.get("paper_ref"),
                       plan["notes"], existing.workspace, mode=plan["mode"], notebook_id=plan.get("notebook_id"),
                       status=data["status"], plan=plan, preflight=data.get("preflight"), env=data.get("env") or {},
                       attempt=data["attempt"], started=data["started"], verification_target=plan.get("target"),
                       workspace_attempt=existing.workspace_attempt,
                       target_source_hashes=plan["target_source_hashes"], execution_policy=existing.execution_policy,
                       dependency_verification=data.get("dependency_verification") or
                       plan["environment"].get("dependency_verification"))
        run.flow = Flow(mode=run.mode, os_name=(run.env.get("os") or {}).get("system", "linux"),
                        has_gpu=bool(run.env.get("gpu")))
        run.flow.enter("plan")
        return run

    @staticmethod
    def _recovery_context(data: dict, reason: str, *, reuse_workspace: bool) -> dict:
        earlier = (data.get("plan") or {}).get("recovery", {})
        spent = data.get("cost_usd")
        earlier_spent = earlier.get("previous_cost_usd", 0)
        return {"reason": reason, "workspace_reused": reuse_workspace, "previous_status": data["status"],
                "previous_cost_usd": round(spent + earlier_spent, 6)
                if spent is not None and earlier_spent is not None else None,
                "previous_requests": (data.get("usage") or {}).get("requests", 0) + earlier.get("previous_requests", 0),
                "previous_active_s": round((data.get("active_s") or 0) + earlier.get("previous_active_s", 0), 1)}

    async def recover(self, run_id: str, version: int, plan_hash: str) -> ReproRun:
        """Prepare a new approval without replaying tools from the prior attempt."""
        previous = persistence.get(run_id)
        if previous is None:
            raise ReproError("RUN_NOT_FOUND", "没有这个复现运行")
        self._require_compatible_history(previous)
        data = previous.snapshot
        prior_plan = data.get("plan")
        if (not prior_plan or prior_plan["version"] != version or prior_plan["hash"] != plan_hash
                or persistence.canonical_hash({k: v for k, v in prior_plan.items() if k != "hash"}) != plan_hash):
            raise ReproError("PLAN_MISMATCH", "计划已变更，请重新打开并核对计划")
        if candidate_id := data.get("recovery_candidate_id"):
            candidate = persistence.get(candidate_id)
            if candidate is None or candidate.snapshot["status"] not in {"awaiting_approval", "approved"}:
                raise ReproError("RUN_BUSY", "恢复计划已经启动或结束，请打开该尝试")
            return self._planned_run(candidate_id, version + 1, candidate.snapshot["plan"]["hash"])
        if data["status"] not in persistence.RECOVERY_STATES or data.get("superseded_by"):
            raise ReproError("RUN_BUSY", "运行仍可能占用工作区，请等待停止后再恢复")
        live = self.runs.get(run_id)
        if live and live.task and not live.task.done():
            raise ReproError("RUN_BUSY", "运行正在收尾，请稍后再恢复")
        root = workspace_root()
        if root is None or previous.workspace is None or previous.workspace.parent != root:
            raise ReproError("WORKSPACE_ENV_UNAVAILABLE", "原工作区与当前配置不匹配")
        draft = self._restore_planned(previous)
        draft.id, draft.status, draft.started = uuid.uuid4().hex[:12], "awaiting_approval", _now()
        draft.execution_policy = {}
        reuse = await asyncio.to_thread(self._prepare_recovery, draft, previous)
        candidate_id = persistence.create_recovery(previous, draft, reuse_workspace=reuse)
        if candidate_id is None:
            raise ReproError("RUN_BUSY", "运行状态已变化，请重新打开当前记录")
        if candidate_id != draft.id:
            candidate = persistence.get(candidate_id)
            if candidate is None or candidate.snapshot["status"] not in {"awaiting_approval", "approved"}:
                raise ReproError("RUN_BUSY", "恢复计划已经启动或结束，请打开该尝试")
            return self._planned_run(candidate_id, version + 1, candidate.snapshot["plan"]["hash"])
        self.runs.pop(run_id, None)
        self.runs[draft.id] = draft
        return draft

    def _prepare_recovery(self, draft: ReproRun, previous: persistence.HistoricalRun) -> bool:
        from ..models.experiment_design import ExperimentDesign
        from .environment import candidate_path, inspect_workspace_environment
        from .experiment_design import bind_experiment_design
        from .probe import probe
        from .recovery_dependencies import partial_install_needs_verification, reusable_dependency_verification
        from .sources import SourceError

        plan = draft.plan
        source_store = self.sources()
        source = source_store.verify_snapshot(plan["source_id"])
        if source["manifest_hash"] != plan["source_manifest_hash"]:
            raise ReproError("SOURCE_CHANGED", "批准的源快照已变化，请重新导入")
        unknown = previous.snapshot["status"] == "interrupted"
        occupied = previous.snapshot.get("error_code") == "SOURCE_DESTINATION_EXISTS"
        research_study = plan.get("research_study")
        may_reuse = research_study is None and not unknown and not occupied
        if may_reuse and draft.workspace.exists() and not self._approved_source_intact(draft):
            raise ReproError("SOURCE_CHANGED", "原工作区源文件已变化，请重新导入并生成计划")
        environment = None
        if may_reuse and draft.mode == "reproduce" and candidate_path(draft.workspace):
            requirement = plan["environment"].get("python_requirement")
            try:
                facts = probe(str(draft.workspace.parent), ["python"])
                environment = inspect_workspace_environment(source_store, draft.workspace, requirement,
                                                            host_python=facts.get("python", []))
                draft.preflight = {**(draft.preflight or {}), "python": facts.get("python", [])}
            except SourceError:
                # A fresh isolated draft remains available if the prior environment cannot be verified.
                pass
        evidence = None
        unverified_partial_install = False
        if environment is not None:
            evidence = reusable_dependency_verification(draft, environment)
            unverified_partial_install = partial_install_needs_verification(
                previous.snapshot.get("recovery_attempts") or [], evidence)
        if environment is not None and not unverified_partial_install:
            body = {**plan, "environment": {**plan["environment"], **environment}, "blockers": []}
            body["environment"].pop("dependency_verification", None)
            draft.dependency_verification = evidence
            if evidence:
                body["environment"]["dependency_verification"] = evidence
            pinned = environment["python"]
            dependencies = plan["environment"].get("dependencies")
            if isinstance(dependencies, dict):
                body["environment"]["dependencies"] = {**dependencies, "python": pinned}
            if draft.verification_target:
                target = draft.verification_target
                draft.verification_target = {**target, "argv": [pinned["executable"], *target["argv"][1:]]}
                body["target"] = draft.verification_target
            body["authorization"] = {**plan["authorization"], "approved_command": _reviewed_command(
                draft.verification_target, draft.mode, pinned, plan["authorization"].get("approval_mode"))}
            reuse = True
            recovery_reason = "已静态核对原工作区解释器；批准后仍需显式执行并验证依赖。"
        else:
            target = draft.verification_target
            draft.dependency_verification = None
            if target:
                target = {**target, "argv": ["python", *target["argv"][1:]]}
            self._prepare_plan(draft, source_store, source, target,
                               approval_mode=plan["authorization"].get("approval_mode"), research_study=research_study)
            body = dict(draft.plan)
            if proposal := plan.get("minimum_validation"):
                body["minimum_validation"] = proposal
                if proposal["status"] == "needs_input":
                    body["blockers"].append(proposal["reason"])
            reuse = False
            recovery_reason = "新尝试使用独立工作区和原始源快照。"
            if unknown:
                recovery_reason = "上次执行是否已停止无法确认。" + recovery_reason
            elif occupied:
                recovery_reason = "原工作区已被占用。" + recovery_reason
            elif unverified_partial_install:
                recovery_reason = "上次安装留下的环境尚未通过依赖核验。" + recovery_reason
        if design := plan.get("experiment_design"):
            bind_experiment_design(body, source, ExperimentDesign.model_validate(design), source_store=source_store)
        body.update(version=plan["version"] + 1, previous_run_id=previous.snapshot["id"],
                    previous_plan_hash=plan["hash"], recovery=self._recovery_context(
                        previous.snapshot, recovery_reason, reuse_workspace=reuse))
        body.pop("hash", None)
        body = persistence.scrub(body)
        draft.plan = {**body, "hash": persistence.canonical_hash(body)}
        draft.note_event("recovery_plan", recovery_reason)
        return reuse

    async def revise_environment(self, run_id: str, version: int, plan_hash: str) -> ReproRun:
        from .environment import inspect_workspace_environment
        from .planner import plan as repository_plan
        from .recovery_dependencies import partial_install_needs_verification, reusable_dependency_verification

        self._require_compatible_history(persistence.get(run_id))
        previous = self.runs.get(run_id)
        if previous is not None and (previous.plan or {}).get("research_study"):
            raise ReproError("RESEARCH_PLAN_SCOPED", "请在原研究讨论中修改实验并准备新版本。")
        if previous is None or not previous.can_revise_environment:
            raise ReproError("WORKSPACE_ENV_UNAVAILABLE",
                             "只有当前进程已暂停的运行可以修订环境，且工作区需有普通文件形式的 .venv")
        if previous.plan["version"] != version or previous.plan["hash"] != plan_hash:
            raise ReproError("PLAN_MISMATCH", "计划已变更，请重新打开并核对计划")
        prior_task = previous.task

        def inspect():
            if not self._approved_source_intact(previous):
                raise ReproError("SOURCE_CHANGED", "工作区源文件已变化，请重新导入并生成计划")
            requirement = previous.plan["environment"].get("python_requirement")
            if requirement is None:
                requirement = repository_plan(previous.workspace).get("python_req")
            environment = inspect_workspace_environment(
                self.sources(), previous.workspace, requirement, host_python=(previous.preflight or {}).get("python", []))
            return requirement, environment, reusable_dependency_verification(previous, environment)

        requirement, environment, evidence = await asyncio.to_thread(inspect)
        if previous.task is not prior_task or not previous.can_revise_environment:
            raise ReproError("RUN_BUSY", "运行状态已变化，请重新打开当前计划")
        if partial_install_needs_verification(previous.recovery_attempts, evidence):
            raise ReproError("WORKSPACE_DEPENDENCIES_UNVERIFIED",
                             "上次安装留下的环境尚未通过依赖核验。请创建独立工作区的恢复计划。")
        pinned = environment["python"]
        target = previous.plan["target"]
        if target:
            target = {**target, "argv": [pinned["executable"], *target["argv"][1:]]}
        prior_env = previous.plan["environment"]
        revised_env = {**prior_env, **environment, "python_requirement": requirement}
        revised_env.pop("dependency_verification", None)
        if evidence:
            revised_env["dependency_verification"] = evidence
        if isinstance(prior_env.get("dependencies"), dict):
            revised_env["dependencies"] = {**prior_env["dependencies"], "python": pinned}
        authorization = dict(previous.plan["authorization"])
        authorization["approved_command"] = _reviewed_command(target, previous.mode, pinned,
                                                              authorization.get("approval_mode"))
        body = {key: value for key, value in previous.plan.items() if key != "hash"}
        body.update(version=version + 1, previous_run_id=previous.id, previous_plan_hash=plan_hash,
                    environment=revised_env, target=target, authorization=authorization, blockers=[],
                    recovery=self._recovery_context(previous.to_dict(), "已核对工作区虚拟环境指纹。", reuse_workspace=True))
        if body.get("experiment_design") is not None:
            source = self.sources().get(body["source_id"])
            if source["manifest_hash"] != body["source_manifest_hash"]:
                raise ReproError("SOURCE_CHANGED", "工作区源文件已变化，请重新导入并生成计划")
            bind_experiment_design(body, source, ExperimentDesign.model_validate(body["experiment_design"]),
                                   source_store=self.sources())
        body = persistence.scrub(body)
        revised_plan = {**body, "hash": persistence.canonical_hash(body)}
        run = ReproRun(uuid.uuid4().hex[:12], previous.project_id, previous.title, previous.repo_url, previous.paper_ref,
                       previous.notes, previous.workspace, mode=previous.mode, notebook_id=previous.notebook_id,
                       status="awaiting_approval", preflight=previous.preflight, env=previous.env,
                       workspace_attempt=previous.workspace_attempt, plan=revised_plan, verification_target=target,
                       target_source_hashes=previous.target_source_hashes, dependency_verification=evidence)
        run.flow = Flow(mode=run.mode, os_name=previous.flow.os_name, has_gpu=previous.flow.has_gpu)
        run.flow.enter("plan")
        run.note_event("environment_revision", "工作区虚拟环境已读取指纹，等待批准后验证解释器")
        if not persistence.revise_environment(previous, run):
            raise ReproError("RUN_BUSY", "当前工作区已有新的运行尝试")
        self.runs.pop(previous.id, None)
        self.runs[run.id] = run
        return run

    def approve(self, run_id: str, version: int, plan_hash: str) -> ReproRun:
        run = self._planned_run(run_id, version, plan_hash)
        self._verify_experiment_review(run)
        if run.plan.get('blockers'):
            raise ReproError('PLAN_BLOCKED', '计划仍有未解决的环境条件，请先核对阻断项。')
        if run.status == "approved":
            return run
        if not persistence.transition(run_id, "awaiting_approval", "approved", plan_hash):
            raise ReproError("RUN_BUSY", "当前状态不能批准此计划")
        run.status, run.checkpoint = "approved", "approved"
        self.runs[run.id] = run
        return run

    def request_receipt(self, run_id: str, request_id: str, input_hash: str | None = None) -> dict | None:
        from . import requests
        try:
            return requests.receipt(run_id, request_id, input_hash)
        except requests.RequestConflict as exc:
            raise ReproError('REQUEST_CONFLICT', str(exc)) from exc

    async def revise_design(self, run_id: str, version: int, plan_hash: str,
                            design: ExperimentDesign, request_id: str):
        from .sources import SourceError
        value = design.model_dump(mode='json')
        fingerprint = persistence.canonical_hash(dict(action='revise_design', plan_version=version,
                                                     plan_hash=plan_hash, experiment_design=value))
        if accepted := self.request_receipt(run_id, request_id, fingerprint):
            return self.get(accepted['run_id'])
        try:
            return await self._revise_design(run_id, version, plan_hash, design, request_id, fingerprint)
        except (ReproError, SourceError):
            # Another process may have accepted after our first lookup, before state validation.
            if accepted := self.request_receipt(run_id, request_id, fingerprint):
                return self.get(accepted['run_id'])
            raise

    async def _revise_design(self, run_id: str, version: int, plan_hash: str,
                             design: ExperimentDesign, request_id: str, fingerprint: str):
        from . import requests
        value = design.model_dump(mode='json')
        previous = persistence.get(run_id)
        self._require_compatible_history(previous)
        if previous is None:
            raise ReproError('RUN_NOT_FOUND', '没有这个复现运行')
        data, plan = previous.snapshot, previous.snapshot.get('plan')
        if plan and plan.get("research_study"):
            raise ReproError("RESEARCH_PLAN_SCOPED", "请在原研究讨论中修改实验并准备新版本。")
        if (not plan or plan['version'] != version or plan['hash'] != plan_hash
                or persistence.canonical_hash({k: v for k, v in plan.items() if k != 'hash'}) != plan_hash):
            raise ReproError('PLAN_MISMATCH', '计划已变更，请重新核对。')
        if data['status'] not in requests.DESIGN_STATES or previous.checkpoint in persistence.RETIRED_CHECKPOINTS or previous.workspace is None:
            raise ReproError('RUN_BUSY', '此尝试当前不能修订设计，请核对运行状态。')
        if workspace_root() is None or previous.workspace.parent != workspace_root():
            raise ReproError('WORKSPACE_ENV_UNAVAILABLE', '原工作区与当前配置不匹配。')
        active = self.runs.get(run_id)
        if active is not None and active.task is not None and not active.task.done():
            raise ReproError('RUN_BUSY', '本轮正在收尾，请稍后修订。')
        if persistence.scrub(value) != value:
            raise ReproError('BAD_EXPERIMENT_DESIGN', '请移除实验条件中的凭据或敏感参数。')
        source_store = self.sources()
        source = await asyncio.to_thread(source_store.verify_snapshot, plan['source_id'])
        if source['manifest_hash'] != plan['source_manifest_hash']:
            raise ReproError('SOURCE_CHANGED', '来源已变化，请重新导入。')
        body = {k: v for k, v in plan.items() if k != 'hash'}
        body.update(version=version + 1, previous_run_id=run_id, previous_plan_hash=plan_hash)
        await asyncio.to_thread(bind_experiment_design, body, source, design, source_store=source_store)
        draft = self._restore_planned(previous)
        draft.id, draft.started = uuid.uuid4().hex[:12], _now()
        draft.status, draft.checkpoint = 'awaiting_approval', 'created'
        draft.execution_policy = {}
        reuse_workspace = bool(plan['environment'].get('workspace_venv'))
        if reuse_workspace and (not self._approved_source_intact(draft) or not self._approved_environment_intact(draft)):
            raise ReproError('WORKSPACE_ENV_UNAVAILABLE', '已审阅的工作区来源或环境发生变化，请先生成恢复计划。')
        body['recovery'] = self._recovery_context(data, '实验条件已重新检查，新计划等待重新批准。', reuse_workspace=reuse_workspace)
        draft.plan = {**body, 'hash': persistence.canonical_hash(body)}
        try:
            accepted = requests.revise_design(previous, draft, request_id, fingerprint, reuse_workspace=reuse_workspace)
        except requests.RequestConflict as exc:
            raise ReproError('REQUEST_CONFLICT', str(exc)) from exc
        if accepted is None:
            raise ReproError('RUN_BUSY', '无法确认独占执行权，当前尝试不能修订。')
        if accepted['run_id'] == draft.id:
            self.runs.pop(run_id, None)
            self.runs[draft.id] = draft
            return draft
        return self.get(accepted['run_id'])

    async def execute(self, run_id: str, version: int, plan_hash: str, *, provider=None, limits=None, store=None) -> ReproRun:
        run = self._planned_run(run_id, version, plan_hash)
        if run.status != "approved":
            raise ReproError("PLAN_NOT_APPROVED", "请先批准此计划")
        await asyncio.to_thread(self._verify_experiment_review, run)
        if run.plan.get('blockers'):
            raise ReproError('PLAN_BLOCKED', '计划仍有未解决的环境条件，请先核对阻断项。')
        owner = uuid.uuid4().hex
        if not persistence.transition(run_id, "approved", "preparing", plan_hash, owner=owner,
                                      research_plan=run.plan if run.plan.get("research_study") else None):
            raise ReproError("RUN_BUSY", "此计划已开始执行")
        run.status, run.lease_owner, run.checkpoint = "preparing", owner, "claimed"
        self.runs[run.id] = run
        run.task = asyncio.create_task(self._execute_approved(run, provider=provider, limits=limits, store=store))
        return run

    def _verify_experiment_review(self, run: ReproRun) -> None:
        from .sources import SourceError

        plan = run.plan
        if plan.get("experiment_design") is None and plan.get("experiment_review") is None:
            return
        source_store = self.sources()
        try:
            source = source_store.verify_snapshot(plan["source_id"])
        except (SourceError, KeyError, TypeError) as exc:
            raise ReproError("SOURCE_CHANGED", "实验设计绑定的来源已不可用，请重新导入。") from exc
        if source["manifest_hash"] != plan["source_manifest_hash"]:
            raise ReproError("SOURCE_CHANGED", "实验设计绑定的来源已变化，请重新生成计划。")
        try:
            design = ExperimentDesign.model_validate(plan["experiment_design"])
            expected: dict = {}
            bind_experiment_design(expected, source, design, source_store=source_store)
            review = ExperimentReview.model_validate(plan["experiment_review"])
        except (KeyError, ValueError) as exc:
            raise ReproError("PLAN_MISMATCH", "实验设计检查无效，请重新生成计划。") from exc
        if expected["experiment_review"] != review.model_dump(mode="json"):
            raise ReproError("PLAN_MISMATCH", "实验设计检查已失效，请重新生成计划。")
        if run.mode == "diagnose" and not run.verification_target:
            return
        if review.status == "blocked":
            raise ReproError("EXPERIMENT_DESIGN_BLOCKED", "实验设计有冲突，请修订方案后批准。")
        if design_needs_confirmation(design, review):
            raise ReproError("EXPERIMENT_DESIGN_NEEDS_INFORMATION", "请先核对影响实验方案的条件。")

    async def _keep_lease(self, run: ReproRun, work: asyncio.Task) -> None:
        while True:
            await asyncio.sleep(persistence.LEASE_SECONDS / 3)
            try:
                if persistence.heartbeat(run.id, run.lease_owner):
                    continue
            except Exception:
                log.warning("repro lease heartbeat failed", exc_info=True)
            work.cancel()
            return

    async def _execute_approved(self, run: ReproRun, *, provider, limits, store) -> None:
        from .sources import SourceError

        task = asyncio.current_task()
        pulse = asyncio.create_task(self._keep_lease(run, task))
        try:
            if run._cancel_requested:
                run.status = "cancelled"
                return
            plan = run.plan
            if plan["blockers"]:
                run.finish("blocked", plan["blockers"][0], ["准备兼容的 Python 后创建新计划"], None, write_file=False)
                run.status = "done"
                return
            source_store = self.sources()
            source = await asyncio.to_thread(source_store.get, plan["source_id"])
            if source["manifest_hash"] != plan["source_manifest_hash"]:
                raise ReproError("SOURCE_CHANGED", "批准的源快照已变化，请重新导入")
            pinned = plan["environment"]["python"]
            if plan["environment"].get("workspace_venv"):
                if not await asyncio.to_thread(self._approved_source_intact, run):
                    raise ReproError("SOURCE_CHANGED", "工作区源文件已变化，请重新导入并生成计划")
                run.approved_environment_intact = lambda: self._approved_environment_intact(run)
                if not await asyncio.to_thread(run.approved_environment_intact):
                    raise ReproError("ENV_CHANGED", "批准的工作区环境已变化，请重新修订并审批")
            else:
                if pinned and not await asyncio.to_thread(self._approved_host_python_intact, pinned):
                    raise ReproError("ENV_CHANGED", "批准的 Python 解释器已变化，请重新生成计划")
                if pinned:
                    run.approved_environment_intact = lambda: self._approved_host_python_intact(pinned)
                await asyncio.to_thread(source_store.copy_to, plan["source_id"], run.workspace)
            if await asyncio.to_thread(snapshot_sources, run) != run.target_source_hashes:
                raise ReproError("SOURCE_CHANGED", "验收来源已变化，请重新导入")
            if run._cancel_requested:
                run.status = "cancelled"
                return
            run.approved_source_intact = lambda: self._approved_source_intact(run)
            # Mark the irreversible boundary before session tools can perform any work.
            if not persistence.heartbeat(run.id, run.lease_owner, "tools_started"):
                raise ReproError("RUN_INTERRUPTED", "执行权已失效，请检查历史记录")
            run.checkpoint = "tools_started"
            await self._setup_session(run, provider, store)
            if run._cancel_requested:
                run.status = "cancelled"
                return
            if pinned and run.approved_environment_intact is not None and not await asyncio.to_thread(
                run.approved_environment_intact
            ):
                raise ReproError("ENV_CHANGED", "批准的 Python 环境已变化，请重新生成或修订计划。")
            if run._cancel_requested:
                run.status = "cancelled"
                return
            valid = not pinned or run.mode != "reproduce" or await self._confined_preflight(run, pinned)
            if run._cancel_requested:
                run.status = "cancelled"
                return
            if not valid:
                context = plan.get("research_study")
                summary = "已批准的 Python 在当前受控运行环境中不可用。"
                run.finish("blocked", summary, ["检查运行环境与 Python 配置后创建新计划"], None)
                if context:
                    run.error = summary
                    run.error_code = (run.steps[-1].get("outcome") if run.steps else None) or "RESEARCH_PREFLIGHT_FAILED"
                run.status = "failed" if context else "done"
                return
            if plan.get("research_study"):
                from .research_execution import run_reviewed_study

                await run_reviewed_study(run)
            else:
                await self._round(run, self._intake_message(run), limits)
        except asyncio.CancelledError:
            run.status, run.error = "interrupted", "执行已中断，请检查最后一步"
            raise
        except (ReproError, SourceError, OSError, ToolError) as exc:
            if run._cancel_requested:
                run.status = "cancelled"
            else:
                run.status = "failed"
                run.error = str(exc) if isinstance(exc, (ReproError, SourceError)) else "工作区或已批准环境无法使用"
                run.error_code = getattr(exc, "code", None)
                log.warning("planned reproduction preparation failed", exc_info=True)
        except Exception:
            run.status, run.error = "failed", "复现准备失败，请检查工作区和服务配置"
            log.warning("planned reproduction failed", exc_info=True)
        finally:
            pulse.cancel()
            await asyncio.gather(pulse, return_exceptions=True)
            if run.status in ("done", "failed", "cancelled", "interrupted"):
                run.finished = run.finished or _now()
            run._db_run()

    def _approved_source_intact(self, run: ReproRun) -> bool:
        from .sources import SourceError

        try:
            return self.sources().workspace_manifest_hash(run.workspace) == run.plan["source_manifest_hash"]
        except (OSError, SourceError):
            return False

    @staticmethod
    def _approved_host_python_intact(pinned: dict) -> bool:
        from .probe import python_binary_identity

        try:
            executable = Path(pinned["executable"])
            canonical, sha256 = python_binary_identity(executable)
            if sha256 != pinned["sha256"] or (pinned.get("canonical_path") and canonical != Path(pinned["canonical_path"])):
                return False
            if base := pinned.get("base"):
                return python_binary_identity(Path(base["path"])) == (Path(base["canonical_path"]), base["sha256"])
            return True
        except (KeyError, OSError, ValueError, RuntimeError):
            return False

    def _approved_environment_intact(self, run: ReproRun) -> bool:
        from .environment import inspect_workspace_environment
        from .sources import SourceError

        environment = run.plan["environment"]
        try:
            current = inspect_workspace_environment(
                self.sources(), run.workspace, environment.get("python_requirement"),
                host_python=(run.preflight or {}).get("python", []))
        except SourceError:
            return False
        return all(current[key] == environment.get(key) for key in ("python", "workspace_venv"))

    def _source_changes(self, run: ReproRun) -> dict:
        from .sources import SourceError

        try:
            store = self.sources()
            source = store.get(run.plan["source_id"])
            if source["manifest_hash"] != run.plan["source_manifest_hash"]:
                return {"status": "original_snapshot_unavailable"}
            current = store.workspace_manifest(run.workspace)
        except (OSError, SourceError):
            return {"status": "workspace_manifest_unavailable"}
        before = {entry["path"]: entry for entry in source["entries"]}
        after = {entry["path"]: entry for entry in current["entries"]}
        changes = []
        for path in sorted(before.keys() | after.keys()):
            if before.get(path) != after.get(path):
                changes.append({"path": path, "before": before.get(path), "after": after.get(path)})
        return {"status": "available", "before_hash": source["manifest_hash"],
                "after_hash": current["manifest_hash"], "entries": changes}

    @staticmethod
    async def _confined_preflight(run: ReproRun, pinned: dict) -> bool:
        run.control = TurnControl()
        argv = [pinned["executable"], "-I", "-S", "--version"]
        display = json.dumps(argv, ensure_ascii=False)
        step = run.begin_step("preflight", display, "核对沙箱内解释器版本")
        step.update(stage="setup", argv=argv, cwd=".")
        services = {**run.session.services, "cancel_token": run.control.token}
        services.pop("approvals", None)
        context = ToolContext(run.session.id, "reviewed-preflight", str(run.workspace), services)
        try:
            timeout = (run.plan or {}).get("authorization", {}).get("preflight_seconds", 15)
            result = await argv_handler(context, argv, timeout_s=timeout, tool="repro_preflight")
            step["logs"] = save_logs(run.workspace, step["id"], result)
            version = f"Python {pinned['version']}"
            verified = result.get("outcome") == "ok" and result.get("exit_code") == 0 and any(
                text.strip() == version for text in (result.get("stdout") or "", result.get("stderr") or ""))
            exit_code, outcome = result.get("exit_code"), result.get("outcome")
        except ToolError as exc:
            verified, exit_code, outcome = False, None, exc.code
        run.end_step(step, exit_code=exit_code, verified=verified, outcome=outcome,
                     checks={"environment:interpreter": verified}, metrics={}, tail="", diagnosis=None)
        run.flow.record(Evidence("setup", display, exit_code, verified, checks={"environment:interpreter": verified},
                                 step_id=step["id"], logs=step.get("logs") or {}))
        return verified

    # ---- create ------------------------------------------------------------------------
    async def create(self, repo_url: str, *, paper_ref: str | None = None, notes: str = "", mode: str = "reproduce",
                     notebook_id: str | None = None, title: str | None = None, provider: Any = None,
                     limits: Limits | None = None, store: SessionStore | None = None, start: bool = True,
                     verification_target: dict | None = None) -> ReproRun:
        if verification_target is not None:
            try:
                verification_target = VerificationTarget.model_validate(verification_target).model_dump()
            except ValueError as exc:
                raise ReproError("BAD_VERIFICATION_TARGET", "验收目标格式无效：需固定来源文件、命令及指标/输出断言") from exc
        root = workspace_root()
        if root is None:
            raise ReproError("WORKSPACE_ROOT_UNSET", "MO_KERNEL_WORKSPACE_ROOT 未配置")
        repo_url = (repo_url or "").strip()
        if mode not in ("reproduce", "diagnose"):
            raise ReproError("BAD_MODE", "mode must be reproduce|diagnose")
        if not repo_url:
            raise ReproError("REPO_REQUIRED", "请提供仓库链接")
        if not (re.match(r"^https://[\w.-]+/[\w.-]+/[\w.-]+(\.git)?/?$", repo_url) or repo_url.startswith("local:")):
            raise ReproError("BAD_REPO_URL", "仓库链接需形如 https://github.com/owner/repo")
        pid = uuid.uuid4().hex[:12]
        rid = uuid.uuid4().hex[:12]
        name = title or repo_url.rstrip("/").removesuffix(".git").split("/")[-1].removeprefix("local:")
        ws = root / f"repro-{pid}"
        run = ReproRun(rid, pid, name, repo_url, paper_ref, notes, ws, mode=mode, notebook_id=notebook_id)
        run.verification_target = verification_target
        run.flow = Flow(mode=mode, os_name="windows" if os.name == "nt" else ("macos" if os.uname().sysname == "Darwin" else "linux"))
        self.runs[rid] = run
        self._db_create(run)
        run.status = "preparing"
        run.note_event("clone", f"正在获取仓库 {repo_url}")
        run.task = asyncio.ensure_future(self._prepare_and_start(run, provider, limits, store, start))
        return run

    async def _prepare_and_start(self, run: ReproRun, provider, limits, store, start: bool) -> None:
        try:
            await asyncio.to_thread(self._fetch_repo, run)
            try:
                run.target_source_hashes = await asyncio.to_thread(snapshot_sources, run)
            except (OSError, ToolError) as exc:
                raise ReproError("TARGET_SOURCE_UNAVAILABLE", "验收目标的来源文件缺失或超出工作区") from exc
            run.note_event("clone", "仓库已就绪")
            run._db_run()
            await self._setup_session(run, provider, store)
            if start:
                await self._round(run, self._intake_message(run), limits)
            else:
                run.status = "pending"
                run._db_run()
        except asyncio.CancelledError:
            run.status, run.error, run.finished = "cancelled", "准备已取消", _now()
            run._db_run()
            raise
        except Exception as exc:
            run.status, run.error, run.finished = "failed", (
                f"{exc.code}: {exc}" if isinstance(exc, ReproError) else "复现准备失败，请检查工作区和服务配置"), _now()
            run._db_run()
            log.warning("legacy reproduction preparation failed", exc_info=True)

    def _fetch_repo(self, run: ReproRun) -> None:
        root = workspace_root()
        assert root is not None
        if run.repo_url.startswith("local:"):  # fixture/offline repos already under the workspace root
            src = (root / run.repo_url.removeprefix("local:")).resolve()
            if root not in src.parents or not src.is_dir():
                raise ReproError("LOCAL_REPO_NOT_FOUND", "local: 仓库必须位于工作区根目录下")
            shutil.copytree(src, run.workspace, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
            return
        from .sources import SourceError, clone_https

        try:
            head = clone_https(run.repo_url, run.workspace)
        except SourceError as exc:
            raise ReproError(exc.code, str(exc)) from exc
        run.note_event("clone", f"commit {head}")

    async def _setup_session(self, run: ReproRun, provider, store) -> None:
        from ..kernel.permissions.setup import configure_session

        if provider is None:
            from ..adapters.model_gateway.gateway import get_model_gateway
            from ..kernel.provider import GatewayProvider

            provider = GatewayProvider(get_model_gateway())
        sh = shell_tool()
        tools = tuple(_guard_repeats(t, run) for t in (READ_TOOL, GREP_TOOL, GLOB_TOOL, sh, WRITE_TOOL, EDIT_TOOL,
                                                      *repro_tools()))
        ws = str(run.workspace)
        session = AgentSession(system_prompt=SYSTEM if sh.name == "bash" else SYSTEM.replace("Use bash only", "Use pwsh only"),
                               profile="repro-engineer", workspace=ws,
                               toolset=ToolSet.of(tools), artifact_dir=run.workspace / ".mo" / "spill")
        hooks = HookBus()
        hooks.on("*", SessionLogger(store or SessionStore()))
        hooks.on("*", lambda ev: self._observe(run, ev))
        await hooks.emit(Event("session/start", {**session.header(), "depth": 0}, session.id))
        run.gate = await configure_session(session, hooks, preset="workspace-write", ui_approvals=True)
        from ..kernel.permissions.tiers import Rule

        # fetch_asset runs its own size-aware approval (Chinese, second confirm over 2 GB); don't ask twice.
        run.gate.table = replace(run.gate.table, rules=(*run.gate.table.rules,
                                                        Rule("fetch_asset", "allow", "*", "fetch_asset 自带大小确认")))
        if run.plan:
            from .lifecycle import ReviewPermissionTable

            run.gate.table = ReviewPermissionTable(run, run.gate.table)
        cache = run.workspace / ".cache"
        home = run.workspace / ".mo" / "home"
        for d in (cache, home):
            d.mkdir(parents=True, exist_ok=True)
        exec_env = {"PIP_CACHE_DIR": str(cache / "pip"), "UV_CACHE_DIR": str(cache / "uv"),
                    "UV_PYTHON_INSTALL_DIR": str(cache / "uv-python"), "UV_LINK_MODE": "copy",
                    "HF_HOME": str(cache / "hf"), "TORCH_HOME": str(cache / "torch"),
                    "XDG_CACHE_HOME": str(cache), "MPLCONFIGDIR": str(cache / "mpl"), "PYTHONUTF8": "1",
                    "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_RETRIES": "0", "UV_HTTP_RETRIES": "0",
                    "MPLBACKEND": "Agg", "WANDB_MODE": "disabled",
                    "PYTHONDONTWRITEBYTECODE": "1"}
        venv_bin = run.workspace / ".venv" / ("Scripts" if run.flow.os_name == "windows" else "bin")
        # `python`/`pip` resolve to the workspace venv from any cwd once it exists (no ../../.venv guessing).
        exec_env["PATH"] = os.pathsep.join([str(venv_bin), os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")])
        exec_env["VIRTUAL_ENV"] = str(run.workspace / ".venv")
        exec_env["UV_PROJECT_ENVIRONMENT"] = str(run.workspace / ".venv")
        if run.flow.os_name != "windows":
            exec_env["HOME"] = str(home)
        else:
            # The restricted launcher runs at Low integrity: only the (labelled) workspace is
            # writable, so %TEMP% (Medium, under the profile) must point inside it, or uv/pip
            # fail creating temp files ("Access is denied" / os error 5).
            tmp = cache / "tmp"
            tmp.mkdir(parents=True, exist_ok=True)
            exec_env.update({"TEMP": str(tmp), "TMP": str(tmp), "UV_TOOL_DIR": str(cache / "uv-tools"),
                             "UV_PYTHON_BIN_DIR": str(cache / "uv-bin"), "UV_NO_MODIFY_PATH": "1",
                             "PIP_NO_INPUT": "1"})
        if os.environ.get("HF_ENDPOINT"):
            exec_env["HF_ENDPOINT"] = os.environ["HF_ENDPOINT"]
        session.services.update(repro_run=run, exec_env=exec_env, provider=provider)
        if run.plan and (pinned := run.plan["environment"]["python"]):
            session.services["repro_python_executable"] = pinned["executable"]
        run.session, run.hooks = session, hooks
        (run.workspace / ".mo").mkdir(exist_ok=True)
        gi = run.workspace / ".mo" / ".gitignore"
        gi.write_text("*\n", encoding="utf-8")

    def _intake_message(self, run: ReproRun) -> str:
        plan = run.plan or {}
        fixed_plan = bool(plan and run.verification_target and run.mode == "reproduce")
        fixed_venv = fixed_plan and bool((plan.get("environment") or {}).get("workspace_venv"))
        fixed_recovery = fixed_plan and bool(plan.get("recovery"))
        parts = [f"复现任务：{run.title}", f"仓库：{run.repo_url}（已克隆到工作区根目录）",
                 f"论文：{run.paper_ref or '未提供'}", f"模式：{'只诊断不执行' if run.mode == 'diagnose' else '复现'}",
                 f"本机系统：{run.flow.os_name}"]
        if fixed_recovery:
            parts.append("这是重新批准的恢复计划。前次尝试的说明仅供理解历史。"
                         "不要重放已取消或状态未知的命令。新版计划未要求环境准备时，直接验证固定目标。")
        if run.notes.strip():
            notes_label = "前次尝试的历史说明：\n" if fixed_recovery else "用户说明：\n"
            parts.append(notes_label + run.notes.strip())
        if run.verification_target:
            parts.append("调用方已固定验收目标（不可修改来源、命令和容差）：\n" +
                         json.dumps(run.verification_target, ensure_ascii=False))
        else:
            parts.append("尚未固定验收目标。执行成功只能支持局部验证，不能报告 reproduced。")
        parts.append("优先用 run_and_verify 的 argv（程序和逐个参数）及 cwd，避免跨平台 shell 引号问题。"
                     "compare_results 仅使用 run_and_verify 返回的实测 observation_id，手填 ours 不作为证据。")
        if plan:
            if fixed_venv:
                environment_guidance = ("已绑定工作区虚拟环境，服务端已重新核对解释器和依赖。"
                                        "请直接验证固定目标，不再探测或创建环境。")
            elif fixed_recovery:
                environment_guidance = ("只在新版计划或固定目标的实际结果显示需要时，才采用准备阶段技能里的环境操作。"
                                        "新增操作须核对当前条件并申请单次审批。")
            else:
                environment_guidance = (
                    "如果已批准安装依赖，用已预检的 Python 在工作区创建普通文件形式的 .venv（venv --copies）。"
                    "安装完成后，请提示用户修订并批准环境计划，受控验证依赖导入和版本后再验收固定目标。"
                    "安装故障按服务端返回的恢复选项处理，换索引或改依赖需修订计划。"
                )
            execution_plan = {key: value for key, value in plan.items() if key != "notes"} if fixed_recovery else plan
            parts.append("服务端已完成环境预检。以下是批准计划的执行字段，请严格遵守验收目标、解释器和工作目录。"
                         "有固定目标时，直接以 run_and_verify 提交已批准的完整 argv 和 cwd。"
                         "本计划已核对的解释器和依赖证据可沿用。来源、环境或相关命令改变时需重新验证。"
                         "查看文件和目录使用 read、grep、glob。" + environment_guidance +
                         "新增命令、安装、下载仍需单独确认。无固定验收目标时，仅做探索性诊断及局部验证。\n"
                         + json.dumps(execution_plan, ensure_ascii=False))
        if fixed_plan:
            parts.append("复用服务端已核对的解释器和源文件。请跳过重复的版本检查、哈希计算和目录列表。")
            if fixed_venv or fixed_recovery:
                parts.append("请从 repro_stage('setup') 开始。用已批准的完整 argv 和 cwd 验证固定目标。")
            else:
                parts.append("请从 repro_stage('probe') 开始。批准计划已经包含来源和验收条件，无需重新编写计划或重复列目录、算哈希。"
                             "按用户说明完成需要审批的环境准备。环境满足条件后，用已批准的完整 argv 和 cwd 验证固定目标。")
            parts.append("在 setup、smoke 或 experiment 中验证通过后，复用该次观测完成后续阶段和报告，不重复执行固定命令。")
        else:
            parts.append("请从 repro_stage('plan') 开始。")
        return "\n".join(parts)

    def _observe(self, run: ReproRun, ev: Event) -> None:
        p, t = ev.payload, ev.type
        if t == "request/start":
            run.requests += 1
        elif t == "request/usage":
            run.usage = run.usage + Usage(int(p.get("prompt") or 0), int(p.get("completion") or 0),
                                          int(p.get("cache_hit") or 0), int(p.get("cache_miss") or 0))
        elif t == "assistant/message":
            msg = p.get("message") or {}
            calls = msg.get("tool_calls") or []
            displayed_text = msg.get("content") or ""
            if run.verification.get("downgrade_reason") and not calls:
                displayed_text = run.summary or ""
            for c in calls:
                run._call_names[c.get("id")] = c.get("name")
            run.timeline.append({"type": "assistant", "text": displayed_text,
                                 "reasoning": (msg.get("reasoning") or "")[:4000],
                                 "tool_calls": [{"id": c.get("id"), "name": c.get("name"),
                                                 "args": _short(c.get("arguments"), 1200)} for c in calls],
                                 "ts": ev.ts})
        elif t == "tool/after":
            msg = p.get("message") or {}
            cid = msg.get("tool_call_id")
            run.timeline.append({"type": "tool", "call_id": cid, "name": run._call_names.get(cid),
                                 "result": _short(msg.get("content") or "", 4000), "ts": ev.ts})
        elif t == "approval/asked":
            from .public_view import public_approval_detail

            run.timeline.append({"type": "approval", "approval_id": p.get("approval_id"), "reason": p.get("reason"),
                                 "tool": p.get("tool"), "call_id": p.get("call_id"), "kind": p.get("kind"),
                                 "detail": public_approval_detail(p.get("detail") or {}), "ts": ev.ts})
        elif t == "approval/decided" and p.get("approval_id"):
            run.timeline.append({"type": "approval_decided", "approval_id": p.get("approval_id"),
                                 "outcome": p.get("outcome"), "ts": ev.ts})

    # ---- rounds --------------------------------------------------------------------
    async def _round(self, run: ReproRun, text: str, limits: Limits | None = None, *,
                     budget: LimitTracker | None = None) -> None:
        assert run.session is not None and run.hooks is not None
        if run._cancel_requested:
            run.status, run.finished = "cancelled", _now()
            run._db_run()
            return
        run.status, run.error, run.stop, run.error_code = "running", None, None, None
        run.start_timer()
        run.rounds += 1
        run._refusals = 0
        run.control = TurnControl()
        run.session.services["cancel_token"] = run.control.token
        run._db_run()
        loop = AgentLoop(run.session.services["provider"], run.session, hooks=run.hooks, control=run.control,
                         gate=run.gate, limits=limits or (Limits(max_steps=30, max_cost_usd=0.12, wall_clock_s=900)
                                                           if run.mode == "diagnose" else
                                                           Limits(max_steps=60, max_cost_usd=0.40, wall_clock_s=2400)))
        # A nudge, short wrap-up and transport recovery all belong to this same
        # approved round; their local limits must not replenish its allowance.
        budget = budget if budget is not None else LimitTracker(loop.limits)
        retry = False
        try:
            from ..services.experiment_expression import ANSWER_LAYOUT_GUIDANCE

            result = await loop.run(text + "\n\n" + ANSWER_LAYOUT_GUIDANCE, budget=budget)
            if (result.stop == "final" and not run._cancel_requested and not run.verdict and not run.pending_questions()
                    and run.control.token.reason is None):
                # The model ended the round without a verdict or a question: one nudge, same session/prefix.
                run.note_event("nudge", "Agent 结束了本轮但没给结论，提醒它出报告或提问")
                result = await loop.run(NUDGE, budget=budget)
            stuck = run.control.token.reason == "doom_loop"
            needs_wrapup = ((result.stop.startswith("limit:") or stuck or result.stop == "final")
                            and not run.verdict and not run.pending_questions() and run.mode != "diagnose"
                            or (stuck and not run.verdict))
            if needs_wrapup and not run._cancel_requested:
                # Budget ran out / stuck in a loop / ignored the nudge: a short, tool-light wrap-up so the user
                # still gets an honest, evidence-based report.
                why = "反复重复同一调用" if stuck else result.stop
                run.note_event("wrapup", f"本轮停止（{why}），让 Agent 按已有证据收尾")
                run.control = TurnControl()
                run.session.services["cancel_token"] = run.control.token
                wrap = AgentLoop(run.session.services["provider"], run.session, hooks=run.hooks, control=run.control,
                                 gate=run.gate, limits=Limits(max_steps=3, max_cost_usd=0.03, wall_clock_s=300))
                result = await wrap.run(WRAPUP, budget=budget)
            run.stop = result.stop
            if result.text:
                run.last_text = run.summary if run.verification.get("downgrade_reason") else result.text
            reason = run.control.token.reason
            if run._cancel_requested or (result.stop == "cancelled" and reason == "user"):
                run.status = "cancelled"
            elif run.pending_questions():
                run.status = "needs_user"
            elif run.verdict:
                run.status = "done"
            elif result.stop.startswith("limit:") or stuck:
                run.status = "blocked"
                run.note_event("limit", f"本轮达到上限（{result.stop}），可点“继续”接着跑")
            else:  # model answered without a verdict: treat as waiting for the user
                run.status = "needs_user" if run.mode != "diagnose" else "done"
        except Exception as exc:  # noqa: BLE001
            if run._cancel_requested:
                run.status = "cancelled"
            elif type(exc).__name__ == "ModelCallError" and (stop := budget.exceeded()):
                run.status, run.stop = "blocked", f"limit:{stop}"
                run.note_event("limit", f"本轮达到上限（{run.stop}）")
            elif type(exc).__name__ == "ModelCallError" and run._model_retries < 2:
                run._model_retries += 1
                retry = True
                run.status = "running"
                run.note_event("retry", "模型调用失败，稍后自动接着上一步继续")
            else:
                run.status, run.error = "failed", "复现执行失败，请查看已记录的步骤"
            log.warning("repro round failed", exc_info=True)
        finally:
            for st in run.steps:
                if st.get("status") == "running":
                    st.update(status="failed", finished=_now(), tail=(st.get("tail") or "") + "\n（本轮结束时仍未完成）")
            run.settle_timer()
            if run.status in ("done", "failed", "cancelled"):
                run.finished = _now()
                await run.hooks.emit(Event("session/end", {"stop": run.status}, run.session.id))
                if run.plan:
                    run.source_changes = await asyncio.to_thread(self._source_changes, run)
            run._db_run()
        if retry:
            await asyncio.sleep(5 * run._model_retries)
            if run._cancel_requested:
                run.status, run.finished = "cancelled", _now()
                run._db_run()
                return
            run.rounds -= 1
            await self._round(run, "（上一次模型调用中断了，请接着刚才的进度继续。）", limits, budget=budget)

    @staticmethod
    def _claim_round(run: ReproRun) -> None:
        owner = uuid.uuid4().hex
        if not persistence.transition(run.id, run.status, "running", run.plan["hash"] if run.plan else None,
                                      owner=owner, boundary="tools_started"):
            raise ReproError("RUN_BUSY", "无法取得此轮执行权")
        run.status, run.lease_owner, run.checkpoint = "running", owner, "tools_started"

    def _start_round(self, run: ReproRun, text: str, *, claimed: bool = False) -> None:
        if (not claimed and run.status in ("running", "preparing")) or (run.task and not run.task.done()):
            raise ReproError("RUN_BUSY", "运行中，不能同时开始新一轮")
        if run.session is None:
            raise ReproError("RUN_STALE", "该运行来自之前的服务进程，无法续跑；请新建复现")
        if run.plan or run.lease_owner:
            if not claimed:
                self._claim_round(run)
            run._cancel_requested = False
            run.task = asyncio.create_task(self._leased_round(run, text))
        else:
            run._cancel_requested = False
            run.task = asyncio.create_task(self._round(run, text))

    async def _leased_round(self, run: ReproRun, text: str) -> None:
        pulse = asyncio.create_task(self._keep_lease(run, asyncio.current_task()))
        try:
            await self._round(run, text)
        except asyncio.CancelledError:
            run.status, run.error, run.finished = "interrupted", "执行已中断，请检查最后一步", _now()
            run._db_run()
            raise
        finally:
            pulse.cancel()
            await asyncio.gather(pulse, return_exceptions=True)

    async def answer(self, run_id: str, answers: dict[str, Any]) -> ReproRun:
        from .execution_policy import is_blocking_scale, scale_answer
        from .recovery import is_install_recovery_card

        run = self.get(run_id)
        self._require_compatible_history(run)
        if (run.to_dict().get("plan") or {}).get("research_study"):
            raise ReproError("RESEARCH_PLAN_SCOPED", "请在原研究讨论中创建恢复方案，重新批准后开始。")
        if isinstance(run, persistence.HistoricalRun):
            raise ReproError("RUN_STALE", "历史记录为只读，请打开仍在运行的会话")
        if run.task and not run.task.done():
            raise ReproError("RUN_BUSY", "本轮正在收尾，请稍后提交回答")
        pending = run.pending_questions()
        if run.status != "needs_user" or not pending:
            raise ReproError("NOT_WAITING", "当前没有待回答的问题")
        from .credentials import get_credentials

        for q in pending:
            raw = answers.get(q["id"])
            if is_blocking_scale(q) and raw not in (None, "", "skip", "no") and not any(
                raw == option["value"] for option in q.get("options", [])
            ):
                raise ReproError("BAD_SCALE_CHOICE", "请选择规模卡提供的选项")
            if (is_install_recovery_card(q) and raw not in (None, "", "skip")
                    and not any(raw == option["value"] for option in q.get("options", []))):
                raise ReproError("BAD_INSTALL_RECOVERY_CHOICE", "请选择安装恢复卡提供的选项。")
        if run.session is None:
            raise ReproError("RUN_STALE", "该会话已结束，请打开恢复计划")
        claimed = bool(run.plan)
        if claimed:
            self._claim_round(run)
        event_id = uuid.uuid4().hex
        lines = ["我对你问题的回答："]
        for q in pending:
            raw = answers.get(q["id"])
            if is_blocking_scale(q) and raw in (None, "", "skip", "no"):
                q["answer"], q["answer_display"] = "skip", "未授权执行"
            elif raw is None or (isinstance(raw, str) and not raw.strip()):
                if q.get("blocking", True) and q["kind"] != "secret" and q.get("default") is None:
                    q["answer"], q["answer_display"] = "skip", "跳过/不知道"
                else:
                    q["answer"] = q.get("default") or "skip"
                    q["answer_display"] = q["answer"]
            elif q["kind"] == "secret":
                name = re.sub(r"[^A-Za-z0-9_.-]", "_", q["id"])[:64] or "secret"
                ref = get_credentials().put(name, str(raw))
                q["answer"], q["answer_display"] = ref, f"已保存到本机凭据库（{ref}）"
            else:
                q["answer"] = raw
                label = next((o["label"] for o in q.get("options", []) if o["value"] == raw), None)
                q["answer_display"] = f"{label}（{raw}）" if label else str(raw)
            q["answered_at"] = _now()
            if is_blocking_scale(q):
                scale_answer(run, q, q["answer"], event_id)
            shown = q["answer_display"] if q["kind"] != "secret" else f"凭据引用 {q['answer']}（在 run_and_verify 的 env_refs 中使用）"
            lines.append(f"- [{q['id']}] {q['question']} → {shown}")
            if q.get("remember") in ("user", "project") and q["kind"] != "secret" and q["answer"] != "skip":
                run._remember({"scope": q["remember"], "project_id": run.project_id,
                               "content": f"{q['question']} → {q['answer_display']}", "source": "user"})
        run.persist_event("answers", {"event_id": event_id, "answers": {q["id"]: q["answer"] for q in pending}})
        if recovery_card := next((card for card in pending if is_install_recovery_card(card)), None):
            decision = recovery_card["answer"]
            run.recovery_state = {**(run.recovery_state or {}), "decision": decision, "answer_event_id": event_id}
            if decision == "use_verified_cache":
                lines.append("仅按已核对的离线命令申请本次批准，工作目录为仓库根目录："
                             + json.dumps(run.recovery_state["offline_argv"], ensure_ascii=False))
            elif decision == "retry_approved_index":
                lines.append("按失败步骤的相同参数、工作目录、依赖和索引申请一次重试批准。")
            elif decision == "verify_workspace_dependencies":
                lines.append("仅按此参数数组申请依赖检查批准，工作目录为仓库根目录："
                             + json.dumps(run.recovery_state["dependency_probe"]["argv"], ensure_ascii=False))
            else:
                run.status = "blocked"
                run._db_run()
                return run
        run._db_run()
        lines.append("请据此继续。")
        self._start_round(run, "\n".join(lines), claimed=claimed)
        return run

    async def continue_(self, run_id: str, text: str = "", client_request_id: str | None = None) -> ReproRun:
        fingerprint = persistence.canonical_hash({'action': 'continue', 'text': text})
        if client_request_id and (accepted := self.request_receipt(run_id, client_request_id, fingerprint)):
            return self.get(accepted['run_id'])
        try:
            return await self._continue_request(run_id, text, client_request_id, fingerprint)
        except ReproError:
            if client_request_id and (accepted := self.request_receipt(run_id, client_request_id, fingerprint)):
                return self.get(accepted['run_id'])
            raise

    async def _continue_request(self, run_id: str, text: str, client_request_id: str | None, fingerprint: str):
        from .execution_policy import is_blocking_scale
        from .recovery import is_install_recovery_card
        from . import requests

        run = self.get(run_id)
        self._require_compatible_history(run)
        if isinstance(run, persistence.HistoricalRun):
            if run.snapshot.get("superseded_by"):
                raise ReproError("RUN_STALE", "工作区已交给新的计划，请打开新尝试")
            if (not text.strip() and run.checkpoint == "claimed" and run.workspace is not None
                    and run.snapshot["status"] == "interrupted" and run.snapshot.get("plan")):
                restored = self._restore_planned(run)
                restored.id = uuid.uuid4().hex[:12]
                restored.status, restored.checkpoint, restored.started = "approved", "approved", _now()
                restored.note_event("recovered", f"从未启动工具的尝试 {run_id} 重新准备")
                if persistence.recover_unstarted(restored, run_id, request_id=client_request_id, input_hash=fingerprint):
                    self.runs[restored.id] = restored
                    return restored
                if client_request_id and (accepted := self.request_receipt(run_id, client_request_id, fingerprint)):
                    return self.get(accepted['run_id'])
            raise ReproError("RECOVERY_UNSAFE", "无法确认上次执行是否完整，历史记录为只读。请新建计划。")
        if run.plan and run.session is None:
            raise ReproError("PLAN_NOT_APPROVED", "请通过计划审批和执行入口启动")
        if run.status not in ("blocked", "needs_user", "done", "failed", "cancelled"):
            raise ReproError("RUN_BUSY", "运行中")
        if any(is_blocking_scale(q) for q in run.pending_questions()):
            raise ReproError("SCALE_ANSWER_REQUIRED", "请先回答当前规模卡")
        if any(is_install_recovery_card(q) for q in run.pending_questions()):
            raise ReproError("INSTALL_RECOVERY_ANSWER_REQUIRED", "请先处理安装恢复卡。")
        if run.plan and (run.recovery_state or {}).get("decision") == "stop":
            raise ReproError("INSTALL_RECOVERY_PLAN_REQUIRED", "已停止安装恢复。请创建新的恢复计划。")
        if run.status == "done" and not text.strip():
            raise ReproError("RUN_DONE", "已完成；如需继续请写下补充说明")
        if run.task and not run.task.done():
            raise ReproError("RUN_BUSY", "本轮正在收尾，请稍后再继续")
        if run.session is None:
            raise ReproError('RUN_STALE', '当前会话无法续跑，请新建计划。')
        claimed = bool(run.plan)
        if client_request_id:
            owner = uuid.uuid4().hex
            try:
                acceptance = requests.claim_round(run, client_request_id, fingerprint, owner)
            except requests.RequestConflict as exc:
                raise ReproError('REQUEST_CONFLICT', str(exc)) from exc
            if acceptance is None:
                raise ReproError('RUN_BUSY', '无法取得此轮执行权，请核对请求状态。')
            accepted, is_new = acceptance
            if not is_new:
                return self.get(accepted['run_id'])
            run.status, run.lease_owner, run.checkpoint = 'running', owner, 'tools_started'
            claimed = True
        elif claimed:
            self._claim_round(run)
        for q in run.pending_questions():
            q["answer"], q["answer_display"] = "skip", "用户未回答，直接继续"
        run.verdict = None if text.strip() else run.verdict
        run.finished = None
        self._start_round(run, text.strip() or "继续。", claimed=claimed)
        return run

    def cancel(self, run_id: str) -> bool:
        run = self.runs.get(run_id)
        if run is None or run.status not in {"running", "preparing"}:
            return False
        run._cancel_requested = True
        if run.control is not None:
            run.control.token.cancel("user")
        return True

    def delete_history(self, run_id: str) -> list[str]:
        active_run_ids = {run.id for run in self.runs.values()
                          if run.status in persistence.ACTIVE or (run.task and not run.task.done())}
        try:
            deleted_ids = persistence.delete_history(run_id, active_run_ids)
        except persistence.HistoryInUse as exc:
            raise ReproError("RUN_BUSY", "同一复现还有尝试正在执行，请结束后再删除历史。") from exc
        if not deleted_ids:
            raise ReproError("RUN_NOT_FOUND", "没有这个复现运行")
        for deleted_id in deleted_ids:
            self.runs.pop(deleted_id, None)
        return deleted_ids

    def get(self, run_id: str) -> ReproRun | persistence.HistoricalRun:
        run = self.runs.get(run_id)
        if run is not None and not run.plan and not run._legacy_persisted:
            return run
        historical = persistence.get(run_id)
        if historical is None:
            raise ReproError("RUN_NOT_FOUND", "没有这个复现运行")
        if run is not None and not run.plan:
            return run
        if (historical.checkpoint in persistence.RETIRED_CHECKPOINTS or historical.snapshot["status"] == "interrupted"
                or historical.snapshot.get("error_code") == persistence.EXECUTION_POLICY_UNSUPPORTED):
            return historical
        if run is not None and (run.task is not None or run.session is not None):
            return run
        if run is not None and historical.snapshot["status"] in {"awaiting_approval", "approved"}:
            run.status, run.checkpoint = historical.snapshot["status"], historical.checkpoint
            return run
        return historical

    def list(self) -> list[dict]:
        items = {row["id"]: row for row in self._db_list()}
        for run in self.runs.values():
            # A different process may have acted on a plan with no live session here.
            saved = items.get(run.id)
            if saved is None:
                if not run.plan and not run._legacy_persisted:
                    items[run.id] = run.to_dict()
                continue
            if (saved.get("recovery_candidate_id") or saved.get('revision_candidate_id') or saved.get("superseded_by") or saved.get("status") == "interrupted"
                    or saved.get("error_code") == persistence.EXECUTION_POLICY_UNSUPPORTED):
                continue
            if not run.plan or run.session is not None or run.task is not None:
                items[run.id] = run.to_dict()
        return sorted(items.values(), key=lambda row: (row["started"], row['id']), reverse=True)

    # ---- db -------------------------------------------------------------------------
    def _db_create(self, run: ReproRun) -> None:
        def fn(s):
            from ..storage.repro_memory_tables import ReproProjectTable, ReproRunTable

            s.add(ReproProjectTable(id=run.project_id, notebook_id=run.notebook_id, title=run.title,
                                    repo_url=run.repo_url, paper_ref=run.paper_ref, status=run.status,
                                    workspace_path=str(run.workspace), env_snapshot=run.preflight))
            s.flush()
            s.add(ReproRunTable(id=run.id, project_id=run.project_id, attempt=run.attempt,
                                status=run.status if run.plan else "preparing", stage=run.flow.stage))
            if run.plan:
                s.flush()
                persistence.write(s, run)
        if run.plan:
            from sqlmodel import Session

            from ..storage.db import get_engine

            with Session(get_engine()) as session:
                fn(session)
                session.commit()
        else:
            run._legacy_persisted = bool(run._db(fn))

    def _db_list(self) -> list[dict]:
        return persistence.list_runs()


_service: ReproService | None = None


def get_repro_service() -> ReproService:
    global _service
    if _service is None:
        _service = ReproService()
    return _service
