"""Dedicated reproduction tools (plan §1.3). All are bound to one run through
``ctx.services['repro_run']``; the tool array is frozen per session (stable cache prefix),
stage skills arrive as tool *results* (appended), never in the system prompt."""

from __future__ import annotations

import asyncio
import os
import re
import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from time import time
from typing import Any, Literal
from urllib.parse import urljoin

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..kernel.permissions.approvals import ApprovalRequest
from ..kernel.tools.builtin.bash import BashArgs, repro_shell_handler as bash_handler
from ..kernel.tools.schema import ToolContext, ToolError, ToolSpec
from ..kernel.textio import clean_ps_noise
from . import compare as cmp
from . import errors, planner, probe, recovery
from .flow import STAGE_ZH, STAGES, Evidence, FlowError
from .contracts import CommandInput, checked_env_refs
from .execution_policy import consume_scale_choice, record_timeout
from .recovery_dependencies import verified_versions, verify_dependency_probe_environment
from .verification import (RunLogCapture, command_matches, evaluate_target, extract_metrics, logs_intact,
                           resolve_observation, sources_intact, target_checks, target_of)

SKILL_DIR = Path(__file__).parent / "skills"
SKILLS = tuple(sorted(p.stem for p in SKILL_DIR.glob("*.md")))
BIG_ASSET = 2 * 1024 ** 3


def skill_text(name: str) -> str:
    path = SKILL_DIR / f"{name}.md"
    if not path.is_file():
        raise ToolError("SKILL_NOT_FOUND", f"no skill {name!r}", resolution=f"one of: {', '.join(SKILLS)}")
    return path.read_text(encoding="utf-8")


def _run(ctx: ToolContext):
    run = ctx.services.get("repro_run")
    if run is None:
        raise ToolError("NO_REPRO_RUN", "this tool only works inside a reproduction run")
    return run


def _inside(ws: Path, rel: str) -> Path:
    p = (ws / rel).resolve()
    if p != ws and ws not in p.parents:
        raise ToolError("PATH_OUTSIDE_WORKSPACE", f"{rel} is outside the workspace")
    return p


def _human(n: int | None) -> str:
    if n is None:
        return "未知大小"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024  # type: ignore[assignment]
    return str(n)


# ---------------------------------------------------------------- stage / skills

class StageArgs(BaseModel):
    stage: Literal["intake", "plan", "probe", "setup", "smoke", "experiment", "compare", "report"]
    note: str = Field("", description="one line: what was done in the previous stage / why moving")


async def _stage(ctx: ToolContext, a: StageArgs) -> dict:
    run = _run(ctx)
    try:
        skills = run.flow.enter(a.stage)
    except FlowError as exc:
        raise ToolError("STAGE_REFUSED", str(exc), resolution="follow the stage order; record evidence with run_and_verify")
    run.on_stage(a.stage, a.note)
    out: dict[str, Any] = {"stage": a.stage, "stage_zh": STAGE_ZH[a.stage], "visited": run.flow.visited}
    if skills:
        out["skills"] = {name: skill_text(name) for name in skills}
    if a.stage in {"experiment", "compare", "report"} and getattr(run, "verification_target", None):
        verified = await asyncio.to_thread(evaluate_target, run)
        if verified["target_verified"]:
            out["verified_target"] = verified
            out["next_action"] = "固定目标已验证。复用这一步的证据生成 repro_report，不重复执行固定命令。"
    return out


class SkillArgs(BaseModel):
    name: str = Field(description="skill name: " + ", ".join(SKILLS))


async def _load_skill(ctx: ToolContext, a: SkillArgs) -> dict:
    run = ctx.services.get("repro_run")
    text = skill_text(a.name)
    if run is not None and a.name not in run.flow.loaded_skills:
        run.flow.loaded_skills.append(a.name)
    return {"skill": a.name, "text": text}


# ---------------------------------------------------------------- probe / plan / deps

class ProbeArgs(BaseModel):
    checks: list[Literal["os", "python", "gpu", "disk", "compilers", "tools", "memory"]] | None = None


async def _env_probe(ctx: ToolContext, a: ProbeArgs) -> dict:
    out = await asyncio.to_thread(probe.probe, ctx.workspace, a.checks)
    run = ctx.services.get("repro_run")
    if run is not None:
        run.on_probe(out)
    if "trusted_uv_aliases" in out:
        return {"uv_alias_instruction": "如用户要求已有 uv 别名，选用 trusted_uv_aliases 中的绝对路径，"
                "原样提交 venv_argv 到 run_and_verify 并单独审批。uv python list 的版本键不能代替主机别名。"
                "列表为空时说明未探测到可信别名。", **out}
    return out


class PlanArgs(BaseModel):
    path: str = Field(".", description="repo directory relative to the workspace")


async def _repo_plan(ctx: ToolContext, a: PlanArgs) -> dict:
    root = _inside(Path(ctx.workspace or "."), a.path)
    return await asyncio.to_thread(planner.plan, root)


class DepArgs(BaseModel):
    path: str = "."
    python: str | None = Field(None, description="python version available, e.g. 3.11")


async def _dep_resolve(ctx: ToolContext, a: DepArgs) -> dict:
    run = ctx.services.get("repro_run")
    root = _inside(Path(ctx.workspace or "."), a.path)
    os_name = run.flow.os_name if run else ("windows" if os.name == "nt" else "linux")
    gpu = bool(run and run.flow.has_gpu)
    cuda = run.cuda if run else None
    return await asyncio.to_thread(planner.resolve, root, python=a.python, os_name=os_name, has_gpu=gpu, cuda=cuda)


# ---------------------------------------------------------------- errors

class ClassifyArgs(BaseModel):
    stderr_tail: str = Field(description="last ~60 lines of the error output")
    cmd: str = ""


async def _classify(ctx: ToolContext, a: ClassifyArgs) -> dict:
    res = errors.classify(a.stderr_tail[-12_000:], a.cmd)
    run = ctx.services.get("repro_run")
    if run is not None:
        run.on_diagnosis(res, a.cmd)
    if res["category"] == "no_gpu" or res["category"] == "cuda_driver_mismatch":
        res["skill_hint"] = "load_skill('cuda-troubleshoot') / 'scale-down'"
    if res["category"] == "path_encoding":
        res["skill_hint"] = "load_skill('windows-quirks')"
    return res


# ---------------------------------------------------------------- run & verify

class Expect(BaseModel):
    exit_code: int | None = Field(0, description="Expected exit code; null omits this check but never permits failed execution")
    files: list[str] = Field(default_factory=list, description="workspace-relative files that must exist after the run")
    regex: str | None = Field(None, description="regex that must match stdout+stderr")
    metrics: list[str] = Field(default_factory=list, description="metric names to extract, e.g. ['accuracy','loss']")


class RunVerifyArgs(CommandInput):
    timeout_s: float = Field(600, ge=1, le=1800)
    expect: Expect = Field(default_factory=Expect)
    env_refs: dict[str, str] = Field(default_factory=dict, max_length=16,
                                     description="env var -> credential reference, e.g. {'HF_TOKEN':'cred:hf_token'}")
    purpose: str = Field("", description="one line: what this run proves")
    estimated_s: float | None = Field(None, ge=0, allow_inf_nan=False,
                                     description="estimated wall time of this run in seconds (from smoke timing, "
                                                         "e.g. s/epoch x epochs). Required for full experiment runs")
    _valid_env = field_validator("env_refs")(checked_env_refs)

    @property
    def long_run(self) -> bool:
        return self.timeout_s >= LONG_RUN_S or (self.estimated_s is not None and self.estimated_s >= LONG_RUN_S)


def _metrics(text: str, names: list[str]) -> dict[str, float]:
    return {o["metric"]: o["value"] for o in extract_metrics(text, names)}


LONG_RUN_S = float(os.environ.get("MO_REPRO_LONG_RUN_S") or 900)
# a lone `&` (not &&, 2>&1, &>, >&) ending a command, or nohup/setsid/disown
_BACKGROUND = re.compile(r"(?<![&>|])&(?![&>])\s*(?:$|\n|;)|\b(?:nohup|setsid|disown)\b|\b(?:Start-Job|Start-Process|Start-ThreadJob)\b", re.I)
_LEADING_CD = re.compile(r"^\s*(cd|pushd|Set-Location|sl)\s", re.I)
_REL_PATH_ERR = re.compile(r"(No such file or directory|FileNotFoundError|cannot find the path)[^\n]*(?:^|[\s'\"(:=])\.{1,2}[/\\]", re.I)

_UV_VENV = re.compile(r"\buv\s+venv\b", re.I)
_UV_VENV_HINT = ("uv venv 失败：不要原样重跑。先 `uv python find <版本>` / `uv python list` 看本机有哪些解释器，"
                 "改用 `uv venv .venv -p <已装 python 的路径>`，或 `python3 -m venv .venv`；需要下载 python 时看 network_blocked。")
_UV_VENV_HINT_WIN = ("uv venv 失败（Windows）：不要原样重跑。先 `uv python find 3.11` / `uv python list` / `py -0p` 看已装解释器，"
                     "改用 `uv venv .venv -p <python.exe 完整路径>`，或 `python -m venv .venv`；venv 里解释器是 "
                     ".venv\\Scripts\\python.exe；若需下载 python 而网络被拦，看 network_blocked 或 ask_user。")


_DIR_MISSING = re.compile(r"DirectoryNotFoundException|Could not find a part of the path", re.I)
# `> f`, `>> f`, `2> f`, `| tee [-a] f`, `Tee-Object [-FilePath] f`, `Out-File [-FilePath] f`
_REDIRECT_TARGETS = re.compile(
    r"(?:(?<![>&\d])\d?>>?(?!&)\s*|\|\s*tee\s+(?:-a\s+)?|\b(?:Tee-Object|Out-File)\s+(?:-(?:File)?Path\s+|-Append\s+)*)"
    r"(\"[^\"]+\"|'[^']+'|[^\s;|&)]+)", re.I)


def _ensure_redirect_dirs(ws: Path, cwd: Path, cmd: str) -> list[str]:
    """Create missing parent dirs of relative redirect targets inside the workspace (runs/…).
    5.1's Tee-Object into a missing runs/x dir fails with DirectoryNotFoundException after the
    whole run already went by."""
    made = []
    for m in _REDIRECT_TARGETS.finditer(cmd):
        target = m.group(1).strip("\"'")
        if not target or target.startswith(("$", "-", "&")) or target.lower() in ("nul", "/dev/null", "$null") \
                or os.path.isabs(target) or ":" in target:
            continue
        parent = (cwd / target.replace("\\", "/")).parent
        try:
            parent.resolve().relative_to(ws.resolve())
        except ValueError:
            continue
        if not parent.exists():
            parent.mkdir(parents=True, exist_ok=True)
            made.append(os.path.relpath(parent, ws).replace("\\", "/"))
    return made


async def _run_and_verify(ctx: ToolContext, a: RunVerifyArgs) -> dict:
    run = _run(ctx)
    if a.expect.regex:
        try:
            re.compile(a.expect.regex)
        except re.error as exc:
            raise ToolError("BAD_REGEX", str(exc), retryable=True) from exc
    ws = Path(ctx.workspace or ".").resolve()
    cwd = _inside(ws, a.cwd)
    cmd = a.cmd or ""
    display = cmd if a.cmd is not None else json.dumps(a.argv, ensure_ascii=False)
    env = {}
    if a.env_refs:
        from .credentials import get_credentials

        creds = get_credentials()
        for var, ref in a.env_refs.items():
            val = creds.get(ref)
            if val is None:
                raise ToolError("CREDENTIAL_MISSING", f"{ref} 未保存", resolution="用 ask_user 的 secret 卡片向用户索取")
            env[var] = val
    if _BACKGROUND.search(cmd):
        raise ToolError("BACKGROUND_UNSUPPORTED", "沙箱里每次调用结束会结束全部子进程，后台（& / nohup / setsid）启动的任务会被立即杀掉。",
                        resolution="前台运行；预计超过单次上限就先用 ask_user 发 scale 卡缩小规模")
    if scale_error := run.check_scale_choice(a):
        raise scale_error
    notes: list[str] = []
    if _LEADING_CD.match(cmd) and a.cwd not in (".", "", "./"):
        # cwd + a leading `cd` stack up (runs/x/runs/x...): anchor at the repo root and let the cmd's cd decide.
        cwd = ws
        notes.append(f"命令自带 cd，已忽略 cwd='{a.cwd}'，从仓库根目录执行")
    if not cwd.is_dir():
        raise ToolError("CWD_MISSING", f"工作目录不存在：{a.cwd}",
                        resolution="不传 cwd（默认仓库根目录），或先建目录；输出请用参数/重定向分开，不要 cd 进新目录")
    rel = os.path.relpath(cwd, ws)
    install = await asyncio.to_thread(recovery.install_scope, run, a.model_dump()) if getattr(run, "plan", None) else None
    recovery_selection = getattr(run, "recovery_state", None) or {}
    dependency_probe = recovery_selection.get("dependency_probe")
    if (recovery_selection.get("decision") != "verify_workspace_dependencies" or not dependency_probe
            or a.argv != dependency_probe["argv"]):
        dependency_probe = None
    if dependency_probe:
        if a.env_refs or rel != ".":
            raise ToolError("DEPENDENCY_PROBE_CHANGED", "请沿用服务端提供的依赖检查参数和工作目录。")
        if ((run.approved_source_intact is not None and not await asyncio.to_thread(run.approved_source_intact))
                or not await asyncio.to_thread(verify_dependency_probe_environment, run, dependency_probe)):
            raise ToolError("ENV_CHANGED", "依赖检查绑定的来源或环境已变化，请修订计划。")
    execution_argv = a.argv
    if install is not None:
        approved_scope = ctx.services.pop("approved_install_scope", None)
        if approved_scope and approved_scope != (ctx.call_id, install["fingerprint"]):
            raise ToolError("INSTALL_PLAN_CHANGED", "批准后安装条件已变化，请重新核对并审批。")
        if error := recovery.validate_install_arguments(a.model_dump(), run=run):
            raise error
        if error := recovery.check_install(run, install):
            raise error
        if (run.recovery_attempts and run.recovery_attempts[-1]["status"] == "failed"
                and run.approved_source_intact is not None
                and not await asyncio.to_thread(run.approved_source_intact)):
            raise ToolError("SOURCE_CHANGED", "安装失败后来源已变化，请重新导入并生成计划。")
        execution_argv = await asyncio.to_thread(recovery.offline_command, run, a.argv, install) or a.argv
    for made in _ensure_redirect_dirs(ws, cwd, cmd):
        notes.append(f"重定向目标目录不存在，已自动创建：{made}")
    consume_scale_choice(run, a)
    step = run.begin_step("command", display, a.purpose)
    step.setdefault("id", uuid.uuid4().hex[:12])
    if install is not None:
        previous = run.recovery_state or {}
        install.update(step_id=step["id"], status="running", previous_step_id=previous.get("step_id"),
                       answer_event_id=previous.get("answer_event_id"))
        run.recovery_attempts.append(install)
        ctx.services["bounded_install_once"] = (ctx.call_id, True)
    target = target_of(run)
    matched = bool(target and command_matches(target, a.cmd, a.argv, rel))
    try:
        bound_sources = matched and sources_intact(run)
        approved_source_intact = getattr(run, "approved_source_intact", None)
        approved_snapshot = matched and (approved_source_intact is None or approved_source_intact())
        with RunLogCapture(ws, step["id"]) as capture:
            step.update(logs=capture.refs, cwd=rel, argv=a.argv)
            run._db_step(step)
            run._db_run()
            def record_output(stream: str, chunk: bytes) -> None:
                capture.write(stream, chunk)
                step["last_output_at"] = time()

            ctx.services["exec_output_once"] = (ctx.call_id, record_output)
            if env:
                ctx.services["exec_env_once"] = (ctx.call_id, env)
            if execution_argv is not None:
                from ..kernel.tools.builtin.bash import argv_handler

                result = await argv_handler(ctx, execution_argv, cwd=rel, timeout_s=a.timeout_s, tool="run_and_verify")
            else:
                result = await bash_handler(ctx, BashArgs(command=cmd, cwd=rel, timeout_s=a.timeout_s))
        logs = capture.finalize(result)
    except BaseException as exc:  # denied approval / sandbox error / cancel: close the step, never leave it spinning
        error = ToolError("EVIDENCE_IO_FAILED", "无法保存工作区日志") if isinstance(exc, OSError) else exc
        if isinstance(error, ToolError):
            tail = f"{error.code}: {error.message}"
        else:  # NotImplementedError() etc. stringify to '' — keep the type and where it came from
            from ..kernel.loop import infra_error

            tail = infra_error(exc).message if isinstance(exc, Exception) else type(exc).__name__
        if install is not None:
            stopped = isinstance(exc, asyncio.CancelledError) or type(exc).__name__ == "Cancelled"
            recovery.record_install_result(run, install, {"category": "cancelled" if stopped else "runner_failure"},
                                           "cancelled" if stopped else "failed")
        run.end_step(step, exit_code=None, verified=False, outcome=getattr(error, "code", type(error).__name__),
                     checks={}, metrics={}, tail=tail[-1500:], diagnosis=None)
        if matched:
            run.flow.record(Evidence(run.flow.stage, display, None, False, step_id=step["id"],
                                     target_checks={"target:execution": False}))
        if error is not exc:
            raise error from exc
        raise
    finally:
        for key in ("exec_env_once", "exec_output_once", "bounded_install_once"):
            if (once := ctx.services.get(key)) and once[0] == ctx.call_id:
                ctx.services.pop(key)
    out_text = (result.get("stdout") or "") + "\n" + (result.get("stderr") or "")
    # PS 5.1 under 2>&1 interleaves ErrorRecord noise ("python : ...", "At line:", "+ ~~~");
    # match against raw and cleaned text so a correct pattern is never defeated by it.
    texts = [out_text, clean_ps_noise(out_text)] if run.flow.os_name == "windows" else [out_text]
    if result.get("note"):
        notes.append(result["note"])
    checks: dict[str, Any] = {}
    exit_code = result.get("exit_code")
    expected_exit_code = target.expected_exit_code if matched else a.expect.exit_code
    ok = (result.get("outcome") == "ok" and exit_code == 0) or (
        result.get("outcome") == "failed" and expected_exit_code not in (None, 0) and exit_code == expected_exit_code)
    if expected_exit_code is not None:
        checks["exit_code"] = exit_code == expected_exit_code
    if not ok:
        checks["outcome"] = False
    for f in a.expect.files:
        try:
            checks[f"file:{f}"] = not os.path.isabs(f) and _inside(ws, f).is_file()
        except (OSError, ToolError):
            checks[f"file:{f}"] = False
    if a.expect.regex:
        checks["regex"] = any(re.search(a.expect.regex, t, re.M) for t in texts)
    target_metrics = tuple(target.metrics) if matched else ()
    names = [*a.expect.metrics, *(m.name for m in target_metrics)]
    observations = extract_metrics(result.get("stdout") or "", names, targets=target_metrics)
    for index, obs in enumerate(observations):
        obs.update(id=f"{step['id']}:{index}", step_id=step["id"], log=logs["stdout"])
    metrics = {o["metric"]: o["value"] for o in observations}
    for m in a.expect.metrics:
        checks[f"metric:{m}"] = m in metrics
    acceptance = target_checks(run, target, result.get("stdout") or "", observations,
                               stderr=result.get("stderr") or "") if matched else {}
    if matched:
        acceptance["target:sources"] = bound_sources and acceptance["target:sources"]
        acceptance["target:approved_snapshot"] = approved_snapshot
        acceptance["target:environment"] = target.env_refs == a.env_refs
        acceptance["target:exit_code"] = exit_code == target.expected_exit_code
        acceptance["target:stdout_complete"] = not result.get("stdout_at_limit", False)
        if target.test_framework:
            acceptance["target:stderr_complete"] = not result.get("stderr_at_limit", False)
    checks.update(acceptance)
    versions = None
    if dependency_probe:
        if (ok and not result.get("stdout_at_limit")
                and (run.approved_source_intact is None or await asyncio.to_thread(run.approved_source_intact))
                and await asyncio.to_thread(verify_dependency_probe_environment, run, dependency_probe)):
            versions = verified_versions(dependency_probe, result.get("stdout") or "")
        checks["environment:dependencies"] = versions is not None
    verified = bool(checks) and all(checks.values()) and ok
    payload = {"verified": verified, "checks": checks, "exit_code": exit_code, "outcome": result.get("outcome"),
               "logs": logs, "observations": observations,
               "metrics": metrics, "stdout_tail": (result.get("stdout") or "")[-3000:],
               "stderr_tail": (result.get("stderr") or "")[-3000:]}
    for key in ("network_blocked", "escalation", "escalated_from", "detail", "stdout_at_limit", "stderr_at_limit"):
        if key in result:
            payload[key] = result[key]
    if result.get("outcome") == "timeout":
        record_timeout(run)
        notes.append("超时：根据已测耗时提出较小方案；下一个命令需要重新确认规模。")
    # pyGAT e2e #2: `cd runs/smoke && python ../../train.py` + "FileNotFoundError: ./data/cora/..." (no quote)
    # got no hint and the agent blamed the sandbox; relative data paths resolve against the process cwd.
    if not verified and (rel != "." or _LEADING_CD.match(cmd)) and _REL_PATH_ERR.search(out_text):
        notes.append("报错是相对路径找不到：脚本按进程当前目录解析 ./data 等路径（不是沙箱问题）。"
                     "多数仓库按 README 从根目录运行：去掉 cwd/开头的 cd，用参数或重定向把输出写到 runs/ 下")
    if not verified and run.flow.os_name == "windows" and "&&" in cmd and "token '&&'" in out_text.replace('"', "'"):
        notes.append("Windows PowerShell 5.1 不支持此命令链：请拆成独立步骤并先验证前一步。")
    if not verified and _DIR_MISSING.search(out_text):
        notes.append("重定向/输出文件的父目录不存在（DirectoryNotFoundException）：先 `New-Item -ItemType Directory -Force runs\\xxx`"
                     "（bash: `mkdir -p`），或把输出写到已存在的目录")
    if not verified and exit_code == 0 and result.get("outcome") == "ok":
        failed = [k for k, v in checks.items() if not v]
        payload["unverified_success"] = True
        notes.append(f"命令本身成功（exit 0），没通过的是验证条件 {failed}：不要原样重跑。"
                     "看 stdout_tail 里真实的输出格式，修正 expect.regex / expect.metrics / expect.files 后再验证"
                     "（例如 `Test set results: loss= 0.7166 accuracy= 0.8340` 用 metrics=['accuracy']）；"
                     "日志若在文件里，用 read 读（UTF-16/BOM 会自动解码）")
    if not verified and _UV_VENV.search(cmd):
        notes.append(_UV_VENV_HINT_WIN if run.flow.os_name == "windows" else _UV_VENV_HINT)
    if notes:
        payload["notes"] = notes
    if not verified:
        payload["diagnosis"] = errors.classify(out_text[-12_000:], display)
    recovery_state = None
    if dependency_probe and result.get("outcome") != "cancelled":
        recovery_state = recovery.record_dependency_probe(run, dependency_probe, step["id"], logs, versions)
        payload["recovery"] = recovery_state
    if install is not None:
        completed = result.get("outcome") == "ok" and exit_code == 0
        cancelled = result.get("outcome") == "cancelled"
        diagnosis = payload.get("diagnosis") or {}
        if result.get("network_blocked"):
            diagnosis = {**diagnosis, "category": "network_policy"}
        elif cancelled:
            diagnosis = {**diagnosis, "category": "cancelled"}
        elif execution_argv != a.argv:
            diagnosis = {**diagnosis, "category": "offline_install_failed"}
        recovery_environment = None
        if (diagnosis.get("category") == "network" and not completed
                and sum(row["fingerprint"] == install["fingerprint"] for row in run.recovery_attempts) == 1):
            recovery_environment = await asyncio.to_thread(recovery.inspect_recovery_environment, run, a.argv, rel)
        recovery_state = recovery.record_install_result(
            run, install, diagnosis, "completed" if completed else "cancelled" if cancelled else "failed",
            environment=recovery_environment)
        if recovery_state:
            payload["recovery"] = recovery_state
    step.update(logs=logs, observations=observations, target_checks=acceptance, cwd=rel, argv=a.argv)
    run.end_step(step, exit_code=exit_code, verified=verified, outcome=result.get("outcome"), checks=checks,
                 metrics=metrics, tail=out_text[-4000:], diagnosis=payload.get("diagnosis"))
    run.flow.record(Evidence(run.flow.stage, display, exit_code, verified, checks, metrics,
                             step["id"], logs, observations, acceptance))
    if recovery_state and result.get("outcome") != "cancelled":
        recovery.pause_install_recovery(run, recovery_state, ctx.services.get("cancel_token"))
    return payload


# ---------------------------------------------------------------- assets

class AssetArgs(BaseModel):
    url: str | None = Field(None, description="direct http(s) URL")
    hf_repo: str | None = Field(None, description="HuggingFace repo id, e.g. 'bert-base-uncased' or 'datasets/imdb'")
    hf_file: str | None = Field(None, description="single file inside hf_repo (recommended)")
    kind: Literal["dataset", "weights", "other"] = "other"
    dest: str = Field(description="workspace-relative destination file path")
    sha256: str | None = None


@asynccontextmanager
async def _asset_response(client, method: str, url: str):
    from ..services.notebook_ingest import MAX_REDIRECTS, SourceIngestError, _guard_host, validate_url_shape

    current = url
    for _ in range(MAX_REDIRECTS + 1):
        try:
            host, port = validate_url_shape(current)
            await _guard_host(host, port)
        except SourceIngestError as exc:
            raise ToolError(exc.code, "无法访问该文件地址，请提供可公开下载的链接") from exc
        async with client.stream(method, current) as response:
            if response.status_code not in (301, 302, 303, 307, 308):
                yield response
                return
            location = response.headers.get("location")
            if not location:
                break
            current = urljoin(current, location)
    raise ToolError("DOWNLOAD_REDIRECT_FAILED", "下载地址重定向无效")


async def _head_size(client, url: str) -> int | None:
    import httpx

    try:
        async with _asset_response(client, "HEAD", url) as response:
            size = response.headers.get("content-length", "")
            return int(size) if response.status_code < 400 and size.isdigit() else None
    except httpx.HTTPError:
        return None


async def _fetch_asset(ctx: ToolContext, a: AssetArgs) -> dict:
    import hashlib

    import httpx
    from ..services import network_config

    run = _run(ctx)
    ws = Path(ctx.workspace or ".")
    dest = _inside(ws, a.dest)
    if not a.url and not (a.hf_repo and a.hf_file):
        raise ToolError("BAD_ASSET", "give url, or hf_repo + hf_file", retryable=True)
    url = a.url
    if not url:
        base = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
        repo = a.hf_repo or ""
        url = f"{base}/{repo}/resolve/main/{a.hf_file}"
    if not re.match(r"^https?://", url or ""):
        raise ToolError("BAD_ASSET", "only http(s) URLs")
    approvals = ctx.services.get("approvals")
    kind_zh = {"dataset": "数据集", "weights": "模型权重", "other": "文件"}[a.kind]
    if approvals is None:
        raise ToolError("APPROVAL_UNAVAILABLE", "downloads need the user's approval")
    headers = {"Accept-Encoding": "identity"}
    async with httpx.AsyncClient(**network_config.httpx_kwargs(timeout=30, trust_env=False, headers=headers)) as client:
        size = await _head_size(client, url)
    outcome = await approvals.request(ApprovalRequest(
        ctx.session_id, "fetch_asset", ctx.call_id,
        f"下载{kind_zh}：{url}，大小 {_human(size)}，保存到工作区 {a.dest}。是否允许？", "tool",
        {"url": url, "size_bytes": size, "dest": a.dest, "kind": a.kind}))
    if outcome != "allowed-once":
        run.note_event("asset", f"用户未允许下载 {url}（{outcome}）")
        return {"downloaded": False, "approval": outcome, "size_bytes": size,
                "note": "用户没有允许下载：不要用其他方式绕过；改问用户本地路径或说明受阻"}
    if size is None or size > BIG_ASSET:
        outcome = await approvals.request(ApprovalRequest(
            ctx.session_id, "fetch_asset", ctx.call_id,
            f"再次确认：该文件{'大小未知' if size is None else '超过 2GB（' + _human(size) + '）'}，下载会占用较多时间和磁盘。确定继续？",
            "tool", {"url": url, "size_bytes": size, "second_confirm": True}))
        if outcome != "allowed-once":
            return {"downloaded": False, "approval": outcome, "size_bytes": size}
    dest.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    total = 0
    tmp = dest.parent / f".mo-asset-{uuid.uuid4().hex}.part"
    try:
        async with httpx.AsyncClient(**network_config.httpx_kwargs(
                timeout=httpx.Timeout(60, read=120), trust_env=False, headers=headers)) as client:
            async with _asset_response(client, "GET", url) as resp:
                if resp.status_code >= 400:
                    raise ToolError("DOWNLOAD_FAILED", f"文件服务返回 HTTP {resp.status_code}",
                                    resolution="401/403 通常需要凭据（ask_user secret）；404 说明链接失效")
                with tmp.open("xb") as fh:
                    async for chunk in resp.aiter_bytes(1 << 20):
                        total += len(chunk)
                        if size is not None and total > size:
                            raise ToolError("DOWNLOAD_SIZE_CHANGED", "下载大小超过已批准的范围，请重新确认")
                        fh.write(chunk)
                        h.update(chunk)
        digest = h.hexdigest()
        if a.sha256 is not None and a.sha256.lower() != digest:
            raise ToolError("DOWNLOAD_HASH_MISMATCH", "文件校验失败，未写入目标路径")
        tmp.replace(dest)
    except httpx.HTTPError as exc:
        raise ToolError("DOWNLOAD_FAILED", "下载连接失败，请检查网络或提供本地文件") from exc
    finally:
        tmp.unlink(missing_ok=True)
    run.add_artifact(a.kind, a.dest, digest, total)
    return {"downloaded": True, "path": a.dest, "size_bytes": total, "sha256": digest, "sha256_ok": True}


# ---------------------------------------------------------------- paper / compare

class PaperArgs(BaseModel):
    source: Literal["readme", "paper", "auto"] = "auto"
    hint: str = Field("", description="experiment/table to look for, e.g. 'MNIST test accuracy'")


async def _paper_numbers(ctx: ToolContext, a: PaperArgs) -> dict:
    run = _run(ctx)
    claims: list[dict] = []
    notes = []
    if a.source in ("readme", "auto"):
        claims += cmp.readme_numbers(Path(ctx.workspace or "."), a.hint)
    if a.source in ("paper", "auto"):
        got, note = await run.paper_claims(a.hint)
        claims += got
        if note:
            notes.append(note)
    if not claims:
        notes.append("README 和论文里都没有找到可对照的数值；报告中写“无可对照数值”，只验证流程")
    return {"claims": claims[:30], "notes": notes}


class CompareRow(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    metric: str
    paper: float | None = None
    ours: float | None = Field(None, description="Deprecated hint; actual value always comes from a verified observation")
    observation_id: str | None = Field(None, description="ID returned by run_and_verify; omit to use the latest verified observation")
    unit: Literal["number", "percent"] = "number"
    setting: str | None = Field(None, description="Omit to use the reviewed target setting. If supplied, it must match that setting exactly.")
    tolerance: float | None = Field(None, ge=0, description="Deprecated hint; tolerance comes from the reviewed target")
    higher_is_better: bool | None = None


class CompareArgs(BaseModel):
    rows: list[CompareRow] = Field(max_length=32)
    scale_note: str | None = Field(None, description="Set only when the run actually used reduced scale (not directly comparable). Omit/null for unchanged scale; never write 'no scale down' here.")


def _build_comparison(run, a: CompareArgs, *, target_observations: dict[str, dict] | None = None) -> dict:
    rows = []
    target = target_of(run)
    expected = {m.name: m for m in target.metrics} if target else {}
    for r in a.rows:
        d = r.model_dump()
        metric = expected.get(r.metric)
        bound = bool(metric and (r.setting is None or r.setting == target.setting))
        d.update(paper=metric.value if bound else None, tolerance=metric.tolerance if bound else None,
                 setting=target.setting if bound else r.setting, source_ref=target.source_ref if bound else None,
                 unit=metric.unit if bound else r.unit, higher_is_better=None)
        if target_observations is not None:
            obs = target_observations.get(r.metric)
        else:
            obs = resolve_observation(run, r.metric, r.observation_id, bound=bound)
        d["ours"] = obs["value"] if obs and obs["unit"] == d["unit"] else None
        d["observation_id"] = obs["id"] if obs else None
        d["evidence"] = obs
        rows.append(d)
    logged_scale = next((f.get("change") or "已缩小实验规模"
                         for f in run.fixes if f.get("kind") == "scale_down"), None)
    scale_note = a.scale_note or (run.comparison or {}).get("scale_note") or logged_scale
    out = cmp.compare(rows, scale_note)
    for row, measured in zip(out["rows"], rows):
        row.update(observation_id=measured["observation_id"], evidence=measured["evidence"],
                   unit=measured["unit"], source_ref=measured["source_ref"])
        if measured["ours"] is None:
            row["note"] = "没有单位一致且日志有效的实测证据，模型填写的数值不作为测量结果"
    out["comparable"] = bool(rows) and not scale_note and all(r["within_tol"] is not None for r in out["rows"])
    return out


async def _compare(ctx: ToolContext, a: CompareArgs) -> dict:
    run = _run(ctx)
    run.comparison = _build_comparison(run, a)
    run.persist_event("compare", run.comparison)
    return run.comparison


# ---------------------------------------------------------------- ask / fix / report

class Option(BaseModel):
    value: str
    label: str


class Card(BaseModel):
    id: str = Field(description="short stable id, e.g. q_gpu")
    kind: Literal["choice", "text", "path", "secret", "confirm", "scale"]
    topic: Literal["gpu", "dataset_path", "credential", "experiment", "scale_down", "budget", "server", "other"] = "other"
    question: str = Field(description="中文问题，一句话")
    why: str = Field("", description="为什么需要这个信息（中文）")
    options: list[Option] = Field(default_factory=list)
    default: str | None = None
    blocking: bool = True
    remember: Literal["user", "project", "none"] = "project"


class AskArgs(BaseModel):
    cards: list[Card] = Field(min_length=1, max_length=3)


async def _ask_user(ctx: ToolContext, a: AskArgs) -> dict:
    run = _run(ctx)
    if run.pending_questions():
        raise ToolError("QUESTION_PENDING", "请先等待当前问题的回答")
    run.ask([c.model_dump() for c in a.cards])
    token = ctx.services.get("cancel_token")
    if token is not None:
        token.cancel("needs_user")  # loop stops at the batch boundary; answers resume the session
    return {"paused": True, "waiting_for": [c.id for c in a.cards],
            "note": "运行已暂停等待用户回答；回答会作为下一条用户消息到达"}


class FixArgs(BaseModel):
    kind: Literal["fix", "scale_down", "fact", "workaround"] = "fix"
    change: str = Field(description="what was changed / the fact (中文)")
    reason: str = ""
    rollback_cmd: str | None = None


async def _fix_log(ctx: ToolContext, a: FixArgs) -> dict:
    run = _run(ctx)
    entry = run.log_fix(a.model_dump())
    return {"logged": True, "id": entry["id"], "total_fixes": len(run.fixes)}


class ReportArgs(BaseModel):
    verdict: Literal["reproduced", "partially_reproduced", "not_reproduced", "blocked", "diagnosed"]
    summary: str = Field(description="中文结论摘要（3~8 句），说明证据、缩小规模与未验证项")
    next_steps: list[str] = Field(default_factory=list)


async def _repro_report(ctx: ToolContext, a: ReportArgs) -> dict:
    run = _run(ctx)
    verification = evaluate_target(run)
    run.verification = verification
    target = target_of(run)
    if target and target.metrics:
        evidence = next((item for item in reversed(run.flow.evidence)
                         if verification["target_verified"] and item.step_id == verification["step_id"]), None)
        observations = {item["metric"]: item for item in evidence.observations} if evidence else {}
        rows = [CompareRow(metric=metric.name) for metric in target.metrics]
        run.comparison = _build_comparison(run, CompareArgs(rows=rows), target_observations=observations)
        run.persist_event("compare", run.comparison)
    try:
        cmp = run.comparison or {}
        scaled = any(f.get("kind") == "scale_down" for f in run.fixes) or bool(cmp.get("scale_note"))
        off = bool(cmp.get("compared")) and (cmp.get("within_tol") or 0) < cmp.get("compared", 0)
        verdict, why = run.flow.judge(a.verdict, scaled=scaled, off_tolerance=off,
                                      target_verified=verification["target_verified"], target_reason=verification["reason"],
                                      evidence=[e for e in run.flow.evidence if logs_intact(run.workspace, e.logs)])
    except FlowError as exc:
        raise ToolError("BAD_VERDICT", str(exc), retryable=True)
    verification["downgrade_reason"] = why
    if why:
        summary = why
    elif verdict == "reproduced":
        summary = f"已确认的验收目标通过验证。执行步骤：{verification['step_id']}。"
    else:
        summary = {"partially_reproduced": "已取得局部运行证据。", "not_reproduced": "本次未达到验收目标。",
                   "blocked": "本次运行受阻。", "diagnosed": "本次完成静态诊断。"}[verdict]
    md = run.finish(verdict, summary, a.next_steps, downgrade=why)
    return {"verdict": verdict, "downgraded_from": a.verdict if why else None, "downgrade_reason": why,
            "verification": verification,
            "report_path": getattr(run, "report_path", ".mo/report.md"), "chars": len(md),
            "note": "报告已生成。最后用 2~4 句中文回复用户结论，不要再调用工具。"}


def repro_tools() -> list[ToolSpec]:
    return [
        ToolSpec("repro_stage", "Enter a reproduction stage (" + " → ".join(STAGES) + "). Returns the stage's skill "
                 "text. The orchestrator refuses skipping ahead without verified evidence.", StageArgs, _stage, "read",
                 concurrent=False),
        ToolSpec("load_skill", "Load an extra skill by name when needed: " + ", ".join(SKILLS), SkillArgs, _load_skill, "read"),
        ToolSpec("env_probe", "Read-only host facts: OS, python versions, GPU/CUDA, disk, memory, compilers, tools. "
                 "On Windows, trusted_uv_aliases gives exact host paths and offline venv argv for separate approval. "
                 "Never ask the user what this can detect.", ProbeArgs, _env_probe, "read", timeout_s=60),
        ToolSpec("repo_plan", "Static read of README + dependency files: commands, entrypoints, python/GPU requirements, "
                 "data/weight URLs, Windows risks, open questions.", PlanArgs, _repo_plan, "read"),
        ToolSpec("dep_resolve", "Install plan for the repo on this OS (venv layout, torch index, risky pins). Plan only; "
                 "run the installs with run_and_verify.", DepArgs, _dep_resolve, "read"),
        ToolSpec("classify_error", "Classify an error (rules first): category, evidence lines, ranked fixes with "
                 "risk and rollback.", ClassifyArgs, _classify, "read"),
        ToolSpec("run_and_verify", "Run one command in the sandbox and verify it against expectations (exit code, files, "
                 "regex, metrics). Prefer argv (program + literal arguments) with separate cwd for portable execution. "
                 "Only verified runs count as execution evidence; full reproduction additionally requires the caller's fixed target. "
                 "Returns log references and measured observation IDs. Failed runs include a diagnosis.",
                 RunVerifyArgs, _run_and_verify, "exec", timeout_s=1900, spill_chars=10_000),
        ToolSpec("fetch_asset", "Download a dataset/weights file into the workspace. Reports the size and asks the user "
                 "first (second confirmation over 2 GB).", AssetArgs, _fetch_asset, "network", timeout_s=3600),
        ToolSpec("paper_numbers", "Expected numbers from README result tables and the paper (PaperQA when the paper is "
                 "in the notebook).", PaperArgs, _paper_numbers, "read", timeout_s=120),
        ToolSpec("compare_results", "Compare reviewed target values with verified observations and their log references.",
                 CompareArgs,
                 _compare, "read"),
        ToolSpec("ask_user", "Pause the run and ask the user up to 3 structured question cards (choice/text/path/secret/"
                 "confirm/scale). Never ask what env_probe can detect. Secrets come back as a credential reference.",
                 AskArgs, _ask_user, "read", concurrent=False),
        ToolSpec("fix_log", "Record a fix / scale-down / workaround / project fact with reason and rollback command.",
                 FixArgs, _fix_log, "read", concurrent=False),
        ToolSpec("repro_report", "Finish: write the reproduction report with a verdict. The orchestrator downgrades "
                 "verdicts that the recorded evidence does not support.", ReportArgs, _repro_report, "read",
                 concurrent=False),
    ]
