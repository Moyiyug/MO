"""Reproduction run service: clone → general agent rounds → pause on ``ask_user`` →
answers resume the SAME session (appended user message: prefix unchanged, cache kept).

One project = one repo (+ optional paper); one run = one kernel ``AgentSession`` over the
project workspace (``MO_KERNEL_WORKSPACE_ROOT/repro-<id>``), sandbox preset
``workspace-write``, UI approvals. DB rows (migration 0017) are a durable index; the live
run object is in memory (a restarted API shows past runs read-only, status ``stale``)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from ..kernel.control import TurnControl
from ..kernel.hooks import Event, HookBus
from ..kernel.limits import Limits, estimate_cost
from ..kernel.loop import AgentLoop
from ..kernel.messages import Usage
from ..kernel.session.model import AgentSession
from ..kernel.session.store import SessionStore
from ..kernel.subscribers import SessionLogger
from ..kernel.tools.builtin.bash import shell_tool
from ..kernel.tools.builtin.files import EDIT_TOOL, GLOB_TOOL, GREP_TOOL, READ_TOOL, WRITE_TOOL
from ..kernel.tools.registry import ToolSet
from ..kernel.tools.schema import ToolError, ToolSpec
from .flow import STAGE_ZH, VERDICT_ZH, Flow
from .tools import repro_tools

log = logging.getLogger(__name__)
CNY_PER_USD = 7.2

SYSTEM = """You are MO's reproduction engineer: a general coding agent in a sandboxed workspace that holds ONE cloned repository (the workspace root is the repo root). Goal: get the repository's main result running on THIS machine and report honestly what was and was not reproduced.

How you work
- Move through stages with repro_stage: plan → probe → setup → smoke → experiment → compare → report. Each stage returns a skill: follow it. Load extra skills with load_skill when a problem needs one.
- Keep the plan, expected numbers, user-provided facts and known pitfalls in .mo/REPRO.md (create it in the plan stage, update it when facts change).
- Detect, don't ask: use env_probe/repo_plan/dep_resolve/read/grep before asking anything. Ask the user (ask_user, max 3 cards, Chinese) only for what cannot be detected: dataset location or download consent, which experiment to reproduce when several exist, acceptable scale-down, credentials (secret card; you receive only a reference like cred:hf_token and pass it via run_and_verify env_refs), servers or resources only the user has.
- Execute with run_and_verify (installs, smoke tests, experiments) and give each run concrete expectations (exit code, files, regex, metric names). Only verified runs are evidence. Use bash only for quick inspection.
- Build the environment inside the workspace (.venv via uv or python -m venv). Never install globally, never sudo. Prefer CPU wheels when there is no GPU. Once .venv exists, PATH and VIRTUAL_ENV already point at it, so plain `python`/`pip` use the venv from any cwd.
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


def _short(v: Any, n: int = 600) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[:n] + f"…（共 {len(s)} 字）"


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
_NOT_COUNTED = ("ASK_SCALE_FIRST", "BACKGROUND_UNSUPPORTED", "CREDENTIAL_MISSING")


def _cmd_key(name: str, args) -> tuple[str, str]:
    """(key, display command) for a command tool. Keyed on what actually runs (cmd + cwd),
    not purpose/timeout wording the model rephrases."""
    if name in ("bash", "pwsh"):
        cmd = getattr(args, "command", "") or ""
        return "bash" + json.dumps(" ".join(cmd.split()), ensure_ascii=False), cmd
    cwd = (getattr(args, "cwd", ".") or ".").strip().replace("\\", "/").rstrip("/") or "."
    exp = getattr(args, "expect", None)
    exp = exp.model_dump() if hasattr(exp, "model_dump") else None
    # expect is part of the key: fixing the verifier (regex/metrics) of a run that exited 0 is a
    # new call, not a doom loop (Windows retest2: pygcn exited 0, regex missed, REPEATED_CALL x4).
    return "rv" + json.dumps([" ".join(args.cmd.split()), "." if cwd in ("", "./") else cwd, exp],
                             ensure_ascii=False, sort_keys=True, default=str), args.cmd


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
    artifacts: list[dict] = field(default_factory=list)
    env: dict = field(default_factory=dict)
    cuda: str | None = None
    comparison: dict | None = None
    verdict: str | None = None
    summary: str | None = None
    report_md: str | None = None
    last_text: str | None = None
    stop: str | None = None
    error: str | None = None
    started: float = field(default_factory=_now)
    finished: float | None = None
    active_s: float = 0.0
    _seq: int = 0
    _call_names: dict = field(default_factory=dict)
    _repeat: dict = field(default_factory=dict)
    _repeat_err: dict = field(default_factory=dict)
    _model_retries: int = 0
    _scale_asked: bool = False
    _need_scale_card: bool = False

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

    def on_diagnosis(self, res: dict, cmd: str) -> None:
        self.diagnoses.append({**res, "cmd": cmd, "ts": _now(), "stage": self.flow.stage})

    def begin_step(self, kind: str, command: str, purpose: str = "") -> dict:
        self._seq += 1
        step = {"id": uuid.uuid4().hex[:12], "seq": self._seq, "stage": self.flow.stage, "kind": kind,
                "command": command, "purpose": purpose, "status": "running", "started": _now()}
        self.steps.append(step)
        return step

    def end_step(self, step: dict, *, exit_code, verified, outcome, checks, metrics, tail, diagnosis) -> None:
        step.update(exit_code=exit_code, verified=verified, outcome=outcome, checks=checks, metrics=metrics,
                    tail=tail, finished=_now(), status="verified" if verified else "failed")
        if diagnosis:
            step["diagnosis"] = {k: diagnosis.get(k) for k in ("category", "confidence", "evidence_lines", "suggested_fixes")}
            self.diagnoses.append({**step["diagnosis"], "cmd": step["command"], "ts": _now(), "stage": step["stage"],
                                   "auto": True})
        self._db_step(step)

    def ask(self, cards: list[dict]) -> None:
        self.question_rounds += 1
        for c in cards:
            self.questions.append({**c, "round": self.question_rounds, "asked_at": _now(), "answer": None})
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
        from .compare import numbers_from_text

        if self.notebook_id:
            try:
                from ..services import notebook_ask_papers as nap

                ask = getattr(nap, "ask_papers_for_notebook", None)
                if ask is not None:
                    res = await asyncio.wait_for(ask(self.notebook_id, f"Report the exact reported numbers for: {hint}"), 90)
                    text = res.get("answer", "") if isinstance(res, dict) else str(res)
                    return numbers_from_text(text, "PaperQA", hint), None
            except Exception as exc:  # noqa: BLE001
                return [], f"PaperQA 不可用：{type(exc).__name__}"
        ref = self.paper_ref or ""
        m = re.search(r"(\d{4}\.\d{4,5})", ref)
        if not m:
            return [], "没有提供论文（或不是 arXiv 链接）；只用 README 数值" if not ref else "论文不是 arXiv 链接，未自动读取"
        try:
            import httpx

            async with httpx.AsyncClient(timeout=30, follow_redirects=True, trust_env=True) as c:
                r = await c.get(f"https://export.arxiv.org/abs/{m.group(1)}")
                text = re.sub(r"<[^>]+>", " ", r.text)
                hr = await c.get(f"https://arxiv.org/html/{m.group(1)}")
                if hr.status_code == 200:
                    text += "\n" + re.sub(r"<[^>]+>", " ", hr.text)[:400_000]
            return numbers_from_text(text, f"arXiv:{m.group(1)}", hint), None
        except Exception as exc:  # noqa: BLE001
            return [], f"读取论文失败：{type(exc).__name__}"

    def finish(self, verdict: str, summary: str, next_steps: list[str], downgrade: str | None) -> str:
        self.verdict, self.summary = verdict, summary
        self.flow.verdict = verdict
        md = self.render_report(next_steps, downgrade)
        self.report_md = md
        path = self.workspace / ".mo" / "report.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(md, encoding="utf-8")
        self.add_artifact("report", ".mo/report.md", None, len(md.encode()))
        return md

    def render_report(self, next_steps: list[str], downgrade: str | None) -> str:
        o = self.env.get("os", {})
        lines = [f"# 复现报告：{self.title}", "",
                 f"- 仓库：{self.repo_url}", f"- 论文：{self.paper_ref or '未提供'}",
                 f"- 结论：**{VERDICT_ZH.get(self.verdict or '', self.verdict)}**" +
                 (f"（模型声称更高，编排器依据证据降级：{downgrade}）" if downgrade else ""),
                 f"- 平台：{o.get('system', '?')} {o.get('arch', '')}；GPU：{self.env.get('gpu_summary', '未探测')}",
                 "", "## 结论摘要", "", self.summary or "", "", "## 验证过的步骤", "",
                 "| # | 阶段 | 命令 | 退出码 | 验证 |", "|---|---|---|---|---|"]
        for s in self.steps:
            cmd = (s.get("command") or "").replace("|", "\\|").replace("\n", " ")[:90]
            lines.append(f"| {s['seq']} | {STAGE_ZH.get(s['stage'], s['stage'])} | `{cmd}` | {s.get('exit_code')} | "
                         f"{'✅' if s.get('verified') else '❌'} |")
        if self.fixes:
            lines += ["", "## 问题与修改", ""]
            for f in self.fixes:
                lines.append(f"- [{f['kind']}] {f['change']}" + (f"（原因：{f['reason']}）" if f.get("reason") else "") +
                             (f"；回滚：`{f['rollback_cmd']}`" if f.get("rollback_cmd") else ""))
        if self.comparison:
            lines += ["", "## 与论文/README 数值对照", "", "| 指标 | 论文 | 本次 | 偏差 | 容差内 |", "|---|---|---|---|---|"]
            for r in self.comparison.get("rows", []):
                lines.append(f"| {r['metric']} | {r['paper']} | {r['ours']} | {r.get('delta')} | "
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
        hit, miss = self.usage.cache_hit_tokens, self.usage.cache_miss_tokens
        d = {"id": self.id, "project_id": self.project_id, "title": self.title, "repo_url": self.repo_url,
             "paper_ref": self.paper_ref, "mode": self.mode, "status": self.status, "stage": self.flow.stage,
             "stage_zh": STAGE_ZH.get(self.flow.stage), "visited": self.flow.visited, "verdict": self.verdict,
             "verdict_zh": VERDICT_ZH.get(self.verdict or ""), "rounds": self.rounds,
             "question_rounds": self.question_rounds, "started": self.started, "finished": self.finished,
             "active_s": round(self.active_s, 1), "session_id": self.session.id if self.session else None,
             "usage": {"prompt": self.usage.prompt_tokens, "completion": self.usage.completion_tokens,
                       "cache_hit": hit, "cache_miss": miss, "requests": self.requests,
                       "cache_hit_rate": round(hit / (hit + miss), 4) if hit + miss else None},
             "cost_usd": self.cost_usd(), "cost_cny": round(self.cost_usd() * CNY_PER_USD, 4),
             "pending_questions": self.pending_questions(), "error": self.error, "stop": self.stop,
             "last_text": self.last_text}
        if full:
            d.update(steps=[{k: v for k, v in s.items()} for s in self.steps], timeline=self.timeline[-400:],
                     questions=self.questions, fixes=self.fixes, diagnoses=self.diagnoses[-20:],
                     artifacts=self.artifacts, env=self.env, comparison=self.comparison, summary=self.summary,
                     report_md=self.report_md, loaded_skills=self.flow.loaded_skills)
        return d

    # ---- persistence (best effort; never breaks the run) ------------------------------
    def _db(self, fn) -> None:
        try:
            from sqlmodel import Session

            from ..storage.db import get_engine

            with Session(get_engine()) as s:
                fn(s)
                s.commit()
        except Exception:  # noqa: BLE001
            log.debug("repro persist failed", exc_info=True)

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
        from datetime import datetime, timezone

        from ..storage.repro_memory_tables import ReproProjectTable, ReproRunTable

        def fn(s):
            row = s.get(ReproRunTable, self.id)
            if row is None:
                return
            row.status, row.stage = self.status, self.flow.stage
            row.summary = json.dumps({"verdict": self.verdict, "summary": self.summary, "cost_usd": self.cost_usd(),
                                      "rounds": self.rounds, "question_rounds": self.question_rounds,
                                      "session_id": self.session.id if self.session else None},
                                     ensure_ascii=False)
            if self.finished:
                row.finished_at = datetime.fromtimestamp(self.finished, timezone.utc)
            s.add(row)
            proj = s.get(ReproProjectTable, self.project_id)
            if proj is not None:
                proj.status = self.status
                s.add(proj)
        self._db(fn)

    def _db_step(self, step: dict) -> None:
        from datetime import datetime, timezone

        from ..storage.repro_memory_tables import ReproStepTable

        def fn(s):
            s.merge(ReproStepTable(id=step["id"], run_id=self.id, seq=step["seq"], stage=step["stage"], kind=step["kind"],
                                   command=step.get("command"), exit_code=step.get("exit_code"),
                                   outcome=step.get("status"),
                                   evidence={k: step.get(k) for k in ("checks", "metrics", "diagnosis", "purpose")},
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

    # ---- create ------------------------------------------------------------------------
    async def create(self, repo_url: str, *, paper_ref: str | None = None, notes: str = "", mode: str = "reproduce",
                     notebook_id: str | None = None, title: str | None = None, provider: Any = None,
                     limits: Limits | None = None, store: SessionStore | None = None, start: bool = True) -> ReproRun:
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
        except ReproError as exc:
            run.status, run.error = "failed", f"{exc.code}: {exc}"
            run.note_event("clone", f"获取仓库失败：{exc}")
            run._db_run()
            return
        run.note_event("clone", "仓库已就绪")
        await self._setup_session(run, provider, store)
        if start:
            await self._round(run, self._intake_message(run), limits)

    def _fetch_repo(self, run: ReproRun) -> None:
        root = workspace_root()
        assert root is not None
        if run.repo_url.startswith("local:"):  # fixture/offline repos already under the workspace root
            src = (root / run.repo_url.removeprefix("local:")).resolve()
            if root not in src.parents or not src.is_dir():
                raise ReproError("LOCAL_REPO_NOT_FOUND", "local: 仓库必须位于工作区根目录下")
            shutil.copytree(src, run.workspace, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
            return
        git = shutil.which("git")
        if git is None:
            raise ReproError("GIT_MISSING", "本机没有 git")
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        res = subprocess.run([git, "clone", "--depth", "1", "--recurse-submodules", "--shallow-submodules",
                              run.repo_url, str(run.workspace)], capture_output=True, timeout=300, env=env)
        if res.returncode != 0:
            msg = res.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["unknown"]
            raise ReproError("CLONE_FAILED", msg[0][:200])
        head = subprocess.run([git, "-C", str(run.workspace), "rev-parse", "--short", "HEAD"], capture_output=True)
        run.note_event("clone", f"commit {head.stdout.decode().strip()}")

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
        cache = run.workspace / ".cache"
        home = run.workspace / ".mo" / "home"
        for d in (cache, home):
            d.mkdir(parents=True, exist_ok=True)
        exec_env = {"PIP_CACHE_DIR": str(cache / "pip"), "UV_CACHE_DIR": str(cache / "uv"),
                    "UV_PYTHON_INSTALL_DIR": str(cache / "uv-python"), "UV_LINK_MODE": "copy",
                    "HF_HOME": str(cache / "hf"), "TORCH_HOME": str(cache / "torch"),
                    "XDG_CACHE_HOME": str(cache), "MPLCONFIGDIR": str(cache / "mpl"), "PYTHONUTF8": "1",
                    "PIP_DISABLE_PIP_VERSION_CHECK": "1", "MPLBACKEND": "Agg", "WANDB_MODE": "disabled",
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
        run.session, run.hooks = session, hooks
        (run.workspace / ".mo").mkdir(exist_ok=True)
        gi = run.workspace / ".mo" / ".gitignore"
        gi.write_text("*\n", encoding="utf-8")

    def _intake_message(self, run: ReproRun) -> str:
        parts = [f"复现任务：{run.title}", f"仓库：{run.repo_url}（已克隆到工作区根目录）",
                 f"论文：{run.paper_ref or '未提供'}", f"模式：{'只诊断不执行' if run.mode == 'diagnose' else '复现'}",
                 f"本机系统：{run.flow.os_name}"]
        if run.notes.strip():
            parts.append("用户说明：\n" + run.notes.strip())
        parts.append("请从 repro_stage('plan') 开始。")
        return "\n".join(parts)

    def _observe(self, run: ReproRun, ev: Event) -> None:
        p, t = ev.payload, ev.type
        if t == "request/usage":
            run.usage = run.usage + Usage(int(p.get("prompt") or 0), int(p.get("completion") or 0),
                                          int(p.get("cache_hit") or 0), int(p.get("cache_miss") or 0))
            run.requests += 1
        elif t == "assistant/message":
            msg = p.get("message") or {}
            calls = msg.get("tool_calls") or []
            for c in calls:
                run._call_names[c.get("id")] = c.get("name")
            run.timeline.append({"type": "assistant", "text": msg.get("content") or "",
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
            run.timeline.append({"type": "approval", "approval_id": p.get("approval_id"), "reason": p.get("reason"),
                                 "tool": p.get("tool"), "ts": ev.ts})
        elif t == "approval/decided" and p.get("approval_id"):
            run.timeline.append({"type": "approval_decided", "approval_id": p.get("approval_id"),
                                 "outcome": p.get("outcome"), "ts": ev.ts})

    # ---- rounds --------------------------------------------------------------------
    async def _round(self, run: ReproRun, text: str, limits: Limits | None = None) -> None:
        assert run.session is not None and run.hooks is not None
        run.status, run.error, run.stop = "running", None, None
        run.rounds += 1
        run._refusals = 0
        run.control = TurnControl()
        run.session.services["cancel_token"] = run.control.token
        run._db_run()
        loop = AgentLoop(run.session.services["provider"], run.session, hooks=run.hooks, control=run.control,
                         gate=run.gate, limits=limits or (Limits(max_steps=30, max_cost_usd=0.12, wall_clock_s=900)
                                                           if run.mode == "diagnose" else
                                                           Limits(max_steps=60, max_cost_usd=0.40, wall_clock_s=2400)))
        t0 = time.time()
        retry = False
        try:
            result = await loop.run(text)
            if (result.stop == "final" and not run.verdict and not run.pending_questions()
                    and run.control.token.reason is None):
                # The model ended the round without a verdict or a question: one nudge, same session/prefix.
                run.note_event("nudge", "Agent 结束了本轮但没给结论，提醒它出报告或提问")
                result = await loop.run(NUDGE)
            stuck = run.control.token.reason == "doom_loop"
            if ((result.stop.startswith("limit:") or stuck or result.stop == "final")
                    and not run.verdict and not run.pending_questions() and run.mode != "diagnose"
                    or (stuck and not run.verdict)):
                # Budget ran out / stuck in a loop / ignored the nudge: a short, tool-light wrap-up so the user
                # still gets an honest, evidence-based report.
                why = "反复重复同一调用" if stuck else result.stop
                run.note_event("wrapup", f"本轮停止（{why}），让 Agent 按已有证据收尾")
                run.control = TurnControl()
                run.session.services["cancel_token"] = run.control.token
                wrap = AgentLoop(run.session.services["provider"], run.session, hooks=run.hooks, control=run.control,
                                 gate=run.gate, limits=Limits(max_steps=3, max_cost_usd=0.03, wall_clock_s=300))
                result = await wrap.run(WRAPUP)
            run.stop = result.stop
            if result.text:
                run.last_text = result.text
            reason = run.control.token.reason
            if run.pending_questions():
                run.status = "needs_user"
            elif run.verdict:
                run.status = "done"
            elif result.stop == "cancelled" and reason == "user":
                run.status = "cancelled"
            elif result.stop.startswith("limit:") or stuck:
                run.status = "blocked"
                run.note_event("limit", f"本轮达到上限（{result.stop}），可点“继续”接着跑")
            else:  # model answered without a verdict: treat as waiting for the user
                run.status = "needs_user" if run.mode != "diagnose" else "done"
        except Exception as exc:  # noqa: BLE001
            if type(exc).__name__ == "ModelCallError" and run._model_retries < 2:
                run._model_retries += 1
                retry = True
                run.status = "running"
                run.note_event("retry", "模型调用失败，稍后自动接着上一步继续")
            else:
                run.status, run.error = "failed", f"{type(exc).__name__}: {exc}"[:400]
            log.warning("repro round failed", exc_info=True)
        finally:
            for st in run.steps:
                if st.get("status") == "running":
                    st.update(status="failed", finished=_now(), tail=(st.get("tail") or "") + "\n（本轮结束时仍未完成）")
            run.active_s += time.time() - t0
            if run.status in ("done", "failed", "cancelled"):
                run.finished = _now()
                await run.hooks.emit(Event("session/end", {"stop": run.status}, run.session.id))
            run._db_run()
        if retry:
            await asyncio.sleep(5 * run._model_retries)
            run.rounds -= 1
            await self._round(run, "（上一次模型调用中断了，请接着刚才的进度继续。）", limits)

    def _start_round(self, run: ReproRun, text: str) -> None:
        if run.status in ("running", "preparing"):
            raise ReproError("RUN_BUSY", "运行中，不能同时开始新一轮")
        if run.session is None:
            raise ReproError("RUN_STALE", "该运行来自之前的服务进程，无法续跑；请新建复现")
        run.task = asyncio.ensure_future(self._round(run, text))

    async def answer(self, run_id: str, answers: dict[str, Any]) -> ReproRun:
        run = self.get(run_id)
        pending = run.pending_questions()
        if run.status != "needs_user" or not pending:
            raise ReproError("NOT_WAITING", "当前没有待回答的问题")
        from .credentials import get_credentials

        lines = ["我对你问题的回答："]
        for q in pending:
            raw = answers.get(q["id"])
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                if q.get("blocking", True) and q["kind"] != "secret" and q.get("default") is None:
                    q["answer"], q["answer_display"] = "skip", "跳过/不知道"
                else:
                    q["answer"] = q.get("default") or "skip"
                    q["answer_display"] = q["answer"]
            elif q["kind"] == "secret":
                name = re.sub(r"[^A-Za-z0-9_.-]", "_", q["id"])[:64]
                ref = get_credentials().put(name, str(raw))
                q["answer"], q["answer_display"] = ref, f"已保存到本机凭据库（{ref}）"
            else:
                q["answer"] = raw
                label = next((o["label"] for o in q.get("options", []) if o["value"] == raw), None)
                q["answer_display"] = f"{label}（{raw}）" if label else str(raw)
            q["answered_at"] = _now()
            shown = q["answer_display"] if q["kind"] != "secret" else f"凭据引用 {q['answer']}（在 run_and_verify 的 env_refs 中使用）"
            lines.append(f"- [{q['id']}] {q['question']} → {shown}")
            if q.get("remember") in ("user", "project") and q["kind"] != "secret" and q["answer"] != "skip":
                run._remember({"scope": q["remember"], "project_id": run.project_id,
                               "content": f"{q['question']} → {q['answer_display']}", "source": "user"})
        run.persist_event("answers", {q["id"]: q["answer"] for q in pending})
        lines.append("请据此继续。")
        self._start_round(run, "\n".join(lines))
        return run

    async def continue_(self, run_id: str, text: str = "") -> ReproRun:
        run = self.get(run_id)
        if run.status not in ("blocked", "needs_user", "done", "failed", "cancelled"):
            raise ReproError("RUN_BUSY", "运行中")
        for q in run.pending_questions():
            q["answer"], q["answer_display"] = "skip", "用户未回答，直接继续"
        run.verdict = None if text.strip() else run.verdict
        if run.status == "done" and not text.strip():
            raise ReproError("RUN_DONE", "已完成；如需继续请写下补充说明")
        run.finished = None
        self._start_round(run, text.strip() or "继续。")
        return run

    def cancel(self, run_id: str) -> bool:
        run = self.runs.get(run_id)
        if run is None or run.control is None or run.status != "running":
            return False
        run.control.token.cancel("user")
        return True

    def get(self, run_id: str) -> ReproRun:
        run = self.runs.get(run_id)
        if run is None:
            raise ReproError("RUN_NOT_FOUND", "没有这个复现运行")
        return run

    def list(self) -> list[dict]:
        live = [r.to_dict() for r in sorted(self.runs.values(), key=lambda r: -r.started)]
        seen = {r["id"] for r in live}
        return live + [r for r in self._db_list() if r["id"] not in seen]

    # ---- db -------------------------------------------------------------------------
    def _db_create(self, run: ReproRun) -> None:
        def fn(s):
            from ..storage.repro_memory_tables import ReproProjectTable, ReproRunTable

            s.add(ReproProjectTable(id=run.project_id, notebook_id=run.notebook_id, title=run.title,
                                    repo_url=run.repo_url, paper_ref=run.paper_ref, status="running",
                                    workspace_path=str(run.workspace)))
            s.flush()
            s.add(ReproRunTable(id=run.id, project_id=run.project_id, attempt=1, status="preparing", stage="intake"))
        run._db(fn)

    def _db_list(self) -> list[dict]:
        try:
            from sqlmodel import Session, select

            from ..storage.db import get_engine
            from ..storage.repro_memory_tables import ReproProjectTable, ReproRunTable

            out = []
            with Session(get_engine()) as s:
                for r, p in s.exec(select(ReproRunTable, ReproProjectTable)
                                   .where(ReproRunTable.project_id == ReproProjectTable.id)
                                   .order_by(ReproRunTable.started_at.desc()).limit(50)):
                    meta = json.loads(r.summary) if r.summary else {}
                    out.append({"id": r.id, "project_id": p.id, "title": p.title, "repo_url": p.repo_url,
                                "paper_ref": p.paper_ref, "status": "stale" if r.status in ("running", "preparing")
                                else r.status, "stage": r.stage, "stage_zh": STAGE_ZH.get(r.stage),
                                "verdict": meta.get("verdict"), "verdict_zh": VERDICT_ZH.get(meta.get("verdict") or ""),
                                "started": r.started_at.timestamp(), "cost_usd": meta.get("cost_usd"),
                                "rounds": meta.get("rounds"), "question_rounds": meta.get("question_rounds"),
                                "pending_questions": [], "readonly": True})
            return out
        except Exception:  # noqa: BLE001
            return []


_service: ReproService | None = None


def get_repro_service() -> ReproService:
    global _service
    if _service is None:
        _service = ReproService()
    return _service
