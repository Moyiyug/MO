"""Evidence-based, single-retry policy for Python dependency installs."""
from __future__ import annotations

import os
import platform
import re
import shutil
import struct
from pathlib import Path, PurePosixPath

from ..kernel.tools.schema import ToolError
from .persistence import canonical_hash

_INSTALL = re.compile(
    r"(?<![\w.-])(?:pip(?:3(?:\.\d+)?)?(?:\.exe)?[\s\"']+(?:[^\s]+\s+)*?install\b|"
    r"uv(?:\.exe)?[\s\"']+(?:(?:pip\s+)?sync|add|tool\s+install)\b)", re.I,
)
_COSMETIC = re.compile(r"(?<!\S)(?:--quiet|--verbose|--disable-pip-version-check|-[qv]+)(?!\S)")
_INDEX_ENV = ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "PIP_NO_INDEX", "PIP_FIND_LINKS", "PIP_CONFIG_FILE",
              "UV_INDEX", "UV_DEFAULT_INDEX", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS",
              "UV_NO_INDEX", "UV_CONFIG_FILE", "UV_OFFLINE")
_INSTALL_ENV_CONTROLS = {*_INDEX_ENV, "PATH", "VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH", "PYTHONUSERBASE",
                         "UV_PYTHON", "UV_PROJECT_ENVIRONMENT", "UV_HTTP_RETRIES", "PIP_RETRIES"}


def _installer(argv: list[str]) -> str | None:
    program = PurePosixPath(argv[0].replace("\\", "/")).name.casefold().removesuffix(".exe")
    arguments = argv[1:]
    if re.fullmatch(r"pip(?:3(?:\.\d+)?)?", program) and "install" in arguments:
        return "pip"
    if re.fullmatch(r"(?:python(?:3(?:\.\d+)?)?|py)", program) and "-m" in arguments:
        offset = arguments.index("-m")
        before, module = arguments[:offset], arguments[offset + 1:]
        if "-c" not in before and module[:1] == ["pip"] and "install" in module[1:]:
            return "python_pip"
    if program == "uv":
        if "pip" in arguments and "install" in arguments or "sync" in arguments:
            return "uv"
        if "add" in arguments or "tool" in arguments and "install" in arguments:
            return "uv_change"
    return None


def _option(identifier, label, reason, *, requires_approval=False, changes=(), stop_after_failures=0):
    return {"id": identifier, "label": label, "reason": reason, "requires_approval": requires_approval,
            "changes": list(changes), "stop_after_failures": stop_after_failures}


def recovery_options(diagnosis: dict, *, environment: dict, attempts: list[dict]) -> list[dict]:
    category = diagnosis.get("category")
    choices = []
    if category == "network" and len(attempts) < 2:
        if environment.get("verified_environment"):
            choices.append(_option("reuse_verified_environment", "复用已核对的环境",
                                   "同一环境中的所需依赖已通过导入和版本检查。", requires_approval=True))
        elif environment.get("dependency_probe"):
            choices.append(_option("verify_workspace_dependencies", "核对现有环境的依赖",
                                   "工作区已有可信解释器，可在受控进程检查所需依赖的导入与版本。",
                                   requires_approval=True))
        if environment.get("verified_cache"):
            choices.append(_option("use_verified_cache", "使用已核对的离线文件",
                                   "所需 wheel 文件、依赖约束及平台已核对。", requires_approval=True,
                                   changes=("从工作区离线文件安装到同一 .venv",), stop_after_failures=1))
        if diagnosis.get("evidence_lines") and environment.get("retry_reviewable", True):
            choices.append(_option("retry_approved_index", "按原索引重试一次",
                                   "日志显示下载或连接故障，尚无依赖冲突证据。", requires_approval=True,
                                   changes=("沿用依赖约束、索引及安装目标",), stop_after_failures=1))
    choices.append(_option("stop", "停止并保留诊断", "可依据已保留的日志核对原因并修订计划。"))
    return choices


def install_scope(run, arguments: dict) -> dict | None:
    plan = getattr(run, "plan", None)
    if not plan:
        return None
    argv = arguments.get("argv")
    command = arguments.get("cmd") or arguments.get("command") or ""
    if not (_installer(argv) if argv else _INSTALL.search(command)):
        return None
    environment = plan.get("environment") or {}
    dependencies = environment.get("dependencies") or {}
    session = getattr(run, "session", None)
    command_env = session.services.get("exec_env", {}) if session else {}
    indexes = {key: command_env.get(key, os.environ.get(key)) for key in _INDEX_ENV}
    if argv:
        normalized = [arg for arg in argv if not _COSMETIC.fullmatch(arg)]
    else:
        normalized = _COSMETIC.sub("", command).strip()
    cwd = str(PurePosixPath((arguments.get("cwd") or ".").replace("\\", "/")))
    target = None
    dependency_inputs = None
    reviewable_inputs = True
    if workspace := getattr(run, "workspace", None):
        from .environment import workspace_python_identity
        from .recovery_wheels import install_requirements

        try:
            facts = getattr(run, "preflight", None) or {}
            target = workspace_python_identity(workspace, host_python=facts.get("python", []))
        except (OSError, ValueError, RuntimeError):
            target = "unavailable"
            reviewable_inputs = False
        if argv and "install" in argv:
            try:
                requested, limits = install_requirements(workspace, argv, cwd=cwd)
                dependency_inputs = {"requirements": sorted(map(str, requested)), "constraints": sorted(map(str, limits))}
            except (OSError, ValueError, StopIteration):
                reviewable_inputs = False
    scope = {
        "plan_hash": plan["hash"],
        "dependency_manifest": dependencies.get("manifest_hash"),
        "dependency_inputs": canonical_hash(dependency_inputs) if dependency_inputs else None,
        "reviewable_inputs": reviewable_inputs,
        "environment_fingerprint": canonical_hash({
            "python": environment.get("python"), "venv": environment.get("workspace_venv"),
            "platform": dependencies.get("platform"), "target": target,
        }),
        "command_fingerprint": canonical_hash({"command": normalized, "cwd": cwd,
                                                "env_refs": arguments.get("env_refs") or {}}),
        "index_fingerprint": canonical_hash(indexes),
    }
    return {**scope, "fingerprint": canonical_hash(scope)}


def validate_install_arguments(arguments: dict, *, run=None) -> ToolError | None:
    argv = arguments.get("argv")
    if not argv:
        return ToolError("INSTALL_ARGV_REQUIRED", "安装依赖请用 run_and_verify 的参数数组逐条提交。")
    if any(arg.partition("=")[0] in {"--system", "--target", "--prefix", "--user", "--root", "-t"} for arg in argv):
        return ToolError("INSTALL_TARGET_CHANGED", "安装目标必须是工作区 .venv。")
    if _INSTALL_ENV_CONTROLS.intersection(key.upper() for key in arguments.get("env_refs", {})):
        return ToolError("INSTALL_PLAN_CHANGED", "安装索引和目标环境不能通过凭据变量改写，请修订计划。")
    if run is not None:
        from .environment import candidate_path

        program = _installer(argv)
        if program == "pip":
            return ToolError("INSTALL_TARGET_CHANGED", "请用工作区 .venv 的 Python -m pip 或 uv pip install。")
        if program == "uv_change":
            return ToolError("INSTALL_PLAN_CHANGED", "改写依赖声明或安装全局工具需要修订计划。")
        explicit_python = None
        for index, arg in enumerate(argv):
            if arg in {"--python", "-p"}:
                explicit_python = (argv[index + 1:index + 2] or [""])[0]
            elif arg.startswith("--python="):
                explicit_python = arg.partition("=")[2]
        targets = [argv[0]] if program == "python_pip" else []
        if explicit_python is not None:
            targets.append(explicit_python)
        for requested in targets:
            if requested.casefold() in {"python", "python.exe", "python3", "python3.exe", "py", "py.exe"}:
                requested = ((run.plan.get("environment") or {}).get("python") or {}).get("executable") or ""
            cwd = arguments.get("cwd") or "."
            actual = Path(os.path.abspath(run.workspace / cwd / requested))
            if actual != candidate_path(run.workspace):
                return ToolError("INSTALL_TARGET_CHANGED", "安装解释器必须指向工作区 .venv。")
    for index, arg in enumerate(argv):
        if arg.startswith("--retries=") and arg != "--retries=0":
            return ToolError("INSTALL_RETRY_LIMIT", "安装恢复由 MO 控制，请将安装器自身的重试次数设为 0。")
        if arg == "--retries" and argv[index + 1:index + 2] != ["0"]:
            return ToolError("INSTALL_RETRY_LIMIT", "安装恢复由 MO 控制，请将安装器自身的重试次数设为 0。")
    return None


def check_install(run, scope: dict) -> ToolError | None:
    current = [attempt for attempt in run.recovery_attempts if attempt["plan_hash"] == scope["plan_hash"]]
    if not current:
        return None
    last = current[-1]
    matching = [attempt for attempt in current if attempt["fingerprint"] == scope["fingerprint"]]
    if last["status"] == "completed":
        if matching:
            return ToolError("INSTALL_ALREADY_HANDLED", "该安装范围已有结果，请核对依赖或生成新版计划。")
        return None
    if last["status"] in {"cancelled", "declined", "running"}:
        return ToolError("INSTALL_STOPPED", "安装已停止或执行状态未确认，请核对日志和环境后生成新版计划。")
    recovery = getattr(run, "recovery_state", None) or {}
    if recovery.get("decision") in {"stop", "skip", "review_new_plan", "inspect_workspace_environment",
                                    "reuse_verified_environment"}:
        return ToolError("INSTALL_STOPPED", "用户已结束本次安装恢复，请按所选操作处理。")
    if (last.get("category") == "network" and recovery.get("decision") == "use_verified_cache"
            and recovery.get("offline_fingerprint") == scope["fingerprint"]):
        return None
    if last["fingerprint"] != scope["fingerprint"]:
        return ToolError("INSTALL_PLAN_CHANGED", "安装命令、索引或环境与失败步骤不同，请修订并审批计划。")
    if last.get("category") == "network" and last.get("reviewable_inputs", True) and len(matching) == 1:
        if recovery.get("decision") == "retry_approved_index":
            return None
        return ToolError("INSTALL_RECOVERY_ANSWER_REQUIRED", "请先在恢复卡选择按原索引重试。")
    return ToolError("INSTALL_RETRY_EXHAUSTED", "此安装已达到重试上限，请保留日志并核对其他恢复条件。")


def record_install_result(run, attempt: dict, diagnosis: dict, status: str, *, environment: dict | None = None) -> dict | None:
    category = diagnosis.get("category")
    attempt.update(status=status, category=category)
    if status == "completed":
        run.recovery_state = None
        return None
    same = [row for row in run.recovery_attempts if row["fingerprint"] == attempt["fingerprint"]]
    environment = {**(environment or {}), "retry_reviewable": attempt.get("reviewable_inputs", True)}
    options = recovery_options(diagnosis, environment=environment, attempts=same)
    run.recovery_state = {"category": category, "stage": run.flow.stage, "step_id": attempt.get("step_id"),
                          "options": options, "attempts_remaining": int(any(
                              option["id"] == "retry_approved_index" for option in options)),
                          **{key: environment[key] for key in ("offline_fingerprint", "offline_argv", "cache_files",
                                                               "cache_missing", "workspace_environment_hash", "dependency_probe")
                             if key in environment}}
    return run.recovery_state


def inspect_recovery_environment(run, argv: list[str], cwd: str) -> dict:
    from .environment import inspect_workspace_environment
    from .probe import python_binary_identity
    from .recovery_dependencies import prepare_dependency_probe
    from .recovery_wheels import inspect_wheelhouse
    from .sources import SourceError, SourceStore

    plan_environment = run.plan["environment"]
    facts = run.preflight or {}
    workspace = run.workspace
    try:
        reviewed = inspect_workspace_environment(SourceStore(workspace.parent), workspace,
                                                 plan_environment.get("python_requirement"),
                                                 host_python=facts.get("python", []))
    except SourceError:
        return {"cache_missing": ["请先准备可核对的工作区 .venv"]}
    result = {}
    manifest = plan_environment.get("dependencies") or {}
    if manifest.get("resolution_status") == "declared_conflict" or any(
        entry.get("direct_reference") for entry in manifest.get("constraints", [])
    ):
        return {**result, "cache_missing": ["当前依赖约束仍有冲突或待核对的直接引用"]}
    constraints = [entry["name"] + (entry.get("specifier") or "") + (
        "; " + entry["marker"] if entry.get("marker") else "") for entry in manifest.get("constraints", [])
        if entry.get("active") is not False]
    if dependency_probe := prepare_dependency_probe(run, argv, cwd, reviewed, constraints):
        result["dependency_probe"] = dependency_probe
    if not (uv := shutil.which("uv")):
        return result
    base = reviewed["workspace_venv"]["base_python"]
    python = next((record for record in facts.get("python", [])
                   if record.get("canonical_path") == base["executable"] and record.get("sha256") == base["sha256"]), {})
    if (python.get("implementation") != "CPython" or python.get("arch") != platform.machine()
            or python.get("bits") != struct.calcsize("P") * 8):
        return {**result, "cache_missing": ["当前无法核对目标解释器的 wheel 兼容性"]}
    wheels = inspect_wheelhouse(workspace, argv, version=base["version"], constraints=constraints, cwd=cwd,
                                abi=python.get("wheel_abi"))
    if not wheels["files"]:
        return {**result, "cache_missing": wheels["missing"]}
    # Always use an independently probed host installer, never a workspace executable named uv.
    try:
        _, uv_hash = python_binary_identity(Path(uv))
    except (OSError, ValueError, RuntimeError):
        return {**result, "cache_missing": ["无法核对离线安装工具"]}
    launcher = Path(reviewed["python"]["executable"]).relative_to(workspace).as_posix()
    offline_argv = ["uv", "--offline", "--no-config", "pip", "install", "--no-index", "--no-deps",
                    "--only-binary", ":all:", "--python", launcher, *(item["path"] for item in wheels["files"])]
    offline_scope = install_scope(run, {"argv": offline_argv})
    return {**result, "verified_cache": True, "offline_argv": offline_argv,
            "offline_fingerprint": offline_scope["fingerprint"], "cache_files": wheels["files"],
            "workspace_environment_hash": canonical_hash({**reviewed, "installer_hash": uv_hash})}


def offline_command(run, argv: list[str], scope: dict) -> list[str] | None:
    state = run.recovery_state or {}
    if state.get("offline_fingerprint") != scope["fingerprint"]:
        return None
    from .environment import inspect_workspace_environment
    from .probe import python_binary_identity
    from .recovery_wheels import wheelhouse_intact
    from .sources import SourceStore

    try:
        workspace = run.workspace
        uv = shutil.which("uv")
        _, uv_hash = python_binary_identity(Path(uv)) if uv else (None, None)
        facts = run.preflight or {}
        reviewed = inspect_workspace_environment(SourceStore(workspace.parent), workspace,
                                                 run.plan["environment"].get("python_requirement"),
                                                 host_python=facts.get("python", []))
        intact = (argv == state["offline_argv"] and uv and wheelhouse_intact(workspace, state["cache_files"])
                  and canonical_hash({**reviewed, "installer_hash": uv_hash}) == state["workspace_environment_hash"])
    except (OSError, ValueError, RuntimeError):
        intact = False
    if not intact:
        raise ToolError("RECOVERY_CACHE_CHANGED", "离线文件或工作区环境已变化，请重新核对并修订计划。")
    return [uv, *argv[1:]]


def record_dependency_probe(run, probe: dict, step_id: str, logs: dict, versions: dict | None) -> dict:
    previous = run.recovery_state
    if versions is not None:
        run.dependency_verification = {key: probe[key] for key in ("source_hash", "target_hash", "environment_hash")}
        run.dependency_verification.update(step_id=step_id, install_step_id=previous["step_id"], logs=logs,
                                           versions=versions, requirements=probe["requirements"],
                                           command_fingerprint=canonical_hash({"argv": probe["argv"], "cwd": "."}))
    environment = {"verified_environment": versions is not None, "verified_cache": bool(previous.get("cache_files"))}
    options = recovery_options({"category": "network", "evidence_lines": ["安装步骤已记录网络故障"]},
                               environment=environment, attempts=[])
    state = {key: value for key, value in previous.items()
             if key not in {"dependency_probe", "decision", "answer_event_id"}}
    state.update(step_id=step_id, install_step_id=previous["step_id"], options=options,
                 dependency_check="verified" if versions is not None else "unverified")
    run.recovery_state = state
    return state


def is_install_recovery_card(card: dict) -> bool:
    return card["id"].startswith("install-recovery-") and card.get("blocking") is True


def pause_install_recovery(run, state: dict, token) -> None:
    if run.pending_questions():
        return
    choices = [{"value": option["id"], "label": option["label"]} for option in state["options"]]
    choices.append({"value": "review_new_plan", "label": "返回计划核对环境和依赖"})
    run.ask([{"id": f"install-recovery-{state['step_id']}", "kind": "choice", "topic": "other",
              "question": "安装已停止，如何处理？", "why": "已保留失败命令和日志。",
              "options": choices,
              "blocking": True, "remember": "none", "default": None}])
    if token is not None:
        token.cancel("needs_user")
