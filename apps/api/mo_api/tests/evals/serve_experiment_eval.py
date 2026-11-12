"""Loopback launcher for the production application with evaluation-only limits."""

from __future__ import annotations

import argparse
import hmac
import importlib
import json
import os
import re
import stat
import sys
import uuid
from contextvars import ContextVar
from pathlib import Path

if __package__:
    from .experiment_eval_approvals import ApprovalOperator
    from .experiment_eval_budget import DEFAULT_ATTEMPT_CAP, MAX_ATTEMPT_CAP, Budget, BudgetExceeded, Limits
    from .experiment_eval_install_fault import INSTALL_ARGV, InstallFault
    from .run_experiment_eval import API_ROOT, CONTROL, ROOT, code_identity
else:
    from experiment_eval_approvals import ApprovalOperator
    from experiment_eval_budget import DEFAULT_ATTEMPT_CAP, MAX_ATTEMPT_CAP, Budget, BudgetExceeded, Limits
    from experiment_eval_install_fault import INSTALL_ARGV, InstallFault
    from run_experiment_eval import API_ROOT, CONTROL, ROOT, code_identity


_ATTEMPT = re.compile(r"(?:repro:)?[0-9a-f]{32}")
_ALLOW = re.compile(
    r"^/(?:api/(?:conversations|notebooks|proposals)(?:/|$)|repro/(?:sources|runs)(?:/|$))"
)
_scope: ContextVar[tuple[str, str] | None] = ContextVar("experiment_eval_scope", default=None)


def _separate(production: list[Path], isolated: Path) -> None:
    isolated = isolated.resolve()
    for path in production:
        path = path.resolve()
        if path == isolated or path.is_relative_to(isolated) or isolated.is_relative_to(path):
            raise ValueError("evaluation output and production storage must be independent")


def _storage_entry(path: Path, *, directory: bool | None = None, venv_alias: bool = False) -> bool:
    """Validate an existing entry without following links. Return whether it is a directory."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (venv_alias and os.name != "nt" and path.name == "lib64" and path.parent.name == ".venv"
            and stat.S_ISLNK(info.st_mode) and os.readlink(path) == "lib"):
        # CPython creates this link even with --copies. Validate its sibling target separately.
        if _storage_entry(path.with_name("lib"), directory=True):
            return False
    is_directory = stat.S_ISDIR(info.st_mode)
    is_single_file = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (is_directory or is_single_file)
            or (directory is not None and directory != is_directory)):
        raise ValueError("evaluation storage contains a linked or unexpected entry")
    return is_directory


def _validate_storage(out: Path, workspace: Path, production: list[Path], directories: tuple[Path, ...],
                      databases: tuple[Path, ...], files: tuple[Path, ...]) -> None:
    try:
        for parent in reversed(out.parents):
            if parent.is_relative_to(ROOT) and parent != ROOT:
                _storage_entry(parent, directory=True)
        _storage_entry(out, directory=True)
        _separate(production, out)
        if workspace.parent != out:
            for parent in reversed(workspace.parents):
                _storage_entry(parent, directory=True)
            _separate([out.parent], workspace)
        for path in files + databases:
            _separate(production, path)
            _storage_entry(path, directory=False)
        for database in databases:
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar = database.with_name(database.name + suffix)
                _separate(production, sidecar)
                _storage_entry(sidecar, directory=False)
        for directory in directories:
            _separate(production, directory)
            if not _storage_entry(directory, directory=True):
                continue
            if directory == out / "indexes":
                _storage_entry(directory / "papers", directory=True)
            pending = [directory]
            while pending:
                for child in pending.pop().iterdir():
                    if _storage_entry(child, venv_alias=directory == workspace):
                        pending.append(child)
    except OSError:
        raise ValueError("evaluation storage could not be checked safely") from None


def _configure(app_root: Path, out: Path, *, workspace: Path | None = None) -> Path:
    if (not out.is_relative_to(ROOT / "output") or ".." in out.relative_to(ROOT).parts
            or not re.fullmatch(r"(before|after)(?:-[a-z0-9-]+)?", out.name)):
        raise ValueError("--out must be a before/after directory in the ignored project output")
    sys.path.insert(0, str(app_root))
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    from dotenv import load_dotenv
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError
    from mo_api.config import get_settings
    from mo_api.kernel import workspace_root
    from mo_api.kernel.session.store import default_session_dir
    from mo_api.services.api_key_store import get_api_key_store, reset_api_key_store

    load_dotenv(ROOT / ".env", override=False)
    production = get_settings()
    default_root = workspace_root.default_windows_root()
    if workspace is None:
        workspace = out / "workspaces"
    else:
        validation_root = default_root.parent / "validation"
        if (not workspace_root._is_windows() or not workspace.is_absolute()
                or not workspace.is_relative_to(validation_root)
                or len(workspace.relative_to(validation_root).parts) < 2
                or ".." in workspace.parts or workspace.name != out.name):
            raise ValueError("--workspace-root must be a dedicated Windows evaluation directory "
                             "under LOCALAPPDATA/MO/validation/<batch> with the same stage name as --out")
    storage = [Path(value) for field in (
        "runtime_dir", "checkpoint_db_path", "execute_checkpoint_db_path", "chroma_index_dir", "paper_index_dir",
        "db_backup_dir", "sandbox_workdir_base",
    ) if (value := getattr(production, field))]
    try:
        database = make_url(production.database_url)
    except ArgumentError:
        raise ValueError("production database settings could not be checked safely") from None
    if database.get_backend_name() == "sqlite" and database.database not in (None, "", ":memory:"):
        name = database.database
        if name.startswith("file:") and database.query.get("uri") == "true":
            from urllib.parse import unquote, urlsplit

            uri = urlsplit(name)
            name = unquote(("//" + uri.netloc if uri.netloc else "") + uri.path)
        if name not in ("", ":memory:") and database.query.get("mode") != "memory":
            storage.append(Path(name))
    storage.extend((default_root, default_session_dir()))
    for env in ("MO_KERNEL_WORKSPACE_ROOT", "MO_KERNEL_SESSION_DIR", "MO_SECRETS_DIR"):
        if os.environ.get(env):
            storage.append(Path(os.environ[env]))
    databases = (out / "test.db", out / "checkpoints.db", out / "execute-checkpoints.db",
                 out.parent / "shared-budget.sqlite3")
    directories = tuple(out / name for name in
                        ("runtime", "indexes", "sessions", "secrets", "backups", "repos")) + (workspace,)
    files = (out / "isolated-server.json", out / "install-faults.jsonl")
    _validate_storage(out, workspace, storage, directories, databases, files)
    # Apply stored credentials in memory to this process only. The test service never writes the real store.
    get_api_key_store().apply_all()
    out.mkdir(parents=True, exist_ok=True)
    workspace.mkdir(parents=True, exist_ok=True)
    os.environ.update(
        DATABASE_URL="sqlite:///" + databases[0].as_posix(),
        CHECKPOINT_DB_PATH=str(databases[1]),
        EXECUTE_CHECKPOINT_DB_PATH=str(databases[2]),
        RUNTIME_DIR=str(out / "runtime"),
        CHROMA_INDEX_DIR=str(out / "indexes"),
        PAPER_INDEX_DIR=str(out / "indexes" / "papers"),
        MO_KERNEL_WORKSPACE_ROOT=str(workspace),
        MO_KERNEL_SESSION_DIR=str(out / "sessions"),
        MO_SECRETS_DIR=str(out / "secrets"),
        MODEL_PROFILES_PATH=str(production.model_profiles_path),
        DB_BACKUP_DIR=str(out / "backups"),
        DB_BACKUP_KEEP="0",
        SANDBOX_WORKDIR_BASE=str(out / "repos"),
        DEMO_MODE="false",
        MO_AGENT_KERNEL="on",
        MO_PAPER_TREE="0",
        MO_PAPER_SEMANTIC="0",
    )
    for variable in ("MO_PROMPT_TRACE", "MO_USAGE_LOG", "MO_CACHE_LOG"):
        os.environ.pop(variable, None)
    get_settings.cache_clear()
    reset_api_key_store()

    def label_isolated(path):
        if Path(path) != workspace:
            return False, "evaluation workspace fallback disabled"
        from mo_api.kernel.sandbox.windows import root_labelable

        return root_labelable(path)

    root = workspace_root.resolve(labelable=label_isolated)
    if root.fallback or root.note or not root.effective or Path(root.effective) != workspace:
        raise ValueError("evaluation workspace unavailable; refusing shared fallback")
    # Use Repro's existing memory backend in both the baseline and current evaluation processes.
    sys.modules["keyring"] = None
    return workspace


def _budgeted_commands(budget: Budget, install_fault: InstallFault | None = None, *, output: str = "") -> None:
    """Limit production sandbox launches across attempts and recovery requests in this journey."""
    bash = importlib.import_module("mo_api.kernel.tools.builtin.bash")
    actual = bash.run_confined

    async def bounded(argv, policy, provider, **kwargs):
        scope = _scope.get()
        if scope is not None and scope[1].startswith("repro:"):
            budget.reserve_command(*scope)
        if install_fault is not None and tuple(argv) == INSTALL_ARGV:
            from mo_api.repro.service import get_repro_service

            argv = install_fault.substitute(scope, argv, policy, kwargs.get("cwd"), get_repro_service().runs.values(),
                                            owns_run=lambda run_id: bool(scope and budget.owns_repro_run(output, scope[1], run_id)))
        return await actual(argv, policy, provider, **kwargs)

    bash.run_confined = bounded


def _price(provider: str, model_name: str) -> tuple[float, float, float] | None:
    import litellm

    price = litellm.model_cost.get(model_name) or litellm.model_cost.get(f"{provider}/{model_name}")
    if not price:
        return None
    prompt_price = price.get("input_cost_per_token")
    output_price = price.get("output_cost_per_token")
    if not isinstance(prompt_price, (int, float)) or not isinstance(output_price, (int, float)):
        return None
    cache_price = price.get("cache_read_input_token_cost")
    return prompt_price, cache_price if isinstance(cache_price, (int, float)) else prompt_price, output_price


def _cost_estimate(price: tuple[float, float, float] | None, usage: dict | None) -> float | None:
    if not price or not usage or not {"prompt_tokens", "completion_tokens"} <= usage.keys():
        return None
    prompt_price, cache_price, output_price = price
    hit = min(usage["prompt_tokens"], usage.get("prompt_cache_hit_tokens", 0))
    return ((usage["prompt_tokens"] - hit) * prompt_price
            + hit * cache_price
            + usage["completion_tokens"] * output_price)


def _legacy_transport_metadata(gateway, gateway_module):
    """Collect budget inputs for the unchanged before baseline."""
    request: ContextVar[dict | None] = ContextVar("baseline_transport_request", default=None)
    usage: ContextVar[dict | None] = ContextVar("baseline_transport_usage", default=None)
    invoke = gateway._invoke_provider
    complete = gateway._complete_provider_call

    async def scoped(profile, kwargs, **options):
        payload = [kwargs.get("messages", []), kwargs.get("tools", [])]
        token = request.set({
            "provider": profile.provider, "model_name": profile.model_name,
            "input_bytes": len(json.dumps(payload, ensure_ascii=False).encode("utf-8")),
            "max_tokens": kwargs.get("max_tokens"),
        })
        try:
            return await invoke(profile, kwargs, **options)
        finally:
            request.reset(token)

    async def observe(*args, **options):
        usage.set(None)
        response = await complete(*args, **options)
        usage.set(gateway_module._safe_token_usage(response))
        return response

    gateway._invoke_provider = scoped
    gateway._complete_provider_call = observe
    return request.get, usage.get


async def _reviewed_preview_receive(request, output: str | None):
    """Use the production local-path checks before forwarding an evaluation source preview."""
    from mo_api.repro.sources import SourceError, _local_root

    if output is None:
        return None
    raw = await request.body()
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict) or set(payload) != {"path"} or not isinstance(payload["path"], str):
            return None
        root = _local_root(Path(output).parent / "fixtures")
        candidate = _local_root(payload["path"])
        if candidate == root or not candidate.is_relative_to(root):
            return None
    except (OSError, SourceError, ValueError):
        return None

    replayed = False

    async def replay():
        nonlocal replayed
        if not replayed:
            replayed = True
            return {"type": "http.request", "body": raw, "more_body": False}
        return await request.receive()

    return replay


def wrap_app(app, budget: Budget, marker: dict, code: dict, *, install_fault: InstallFault | None = None):
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from mo_api.adapters.model_gateway.cache_telemetry import current_call_site
    from mo_api.adapters.model_gateway import gateway as gateway_module
    from mo_api.adapters.model_gateway.gateway import (
        current_provider_meta, get_model_gateway, push_report_timeout_cap, push_transport_guard,
        push_transport_observer, reset_report_timeout_cap, reset_transport_guard, reset_transport_observer,
    )
    from mo_api.adapters.model_gateway.profiles import get_profile_store

    store = get_profile_store()
    profiles = {role: store.roles[role] for role in ("fast", "thinking")}
    if install_fault is None:
        _budgeted_commands(budget)
    else:
        _budgeted_commands(budget, install_fault, output=marker["output"])
    gateway = get_model_gateway()
    request_meta = getattr(gateway_module, "current_transport_request", None)
    if request_meta is None:
        request_meta, baseline_usage = _legacy_transport_metadata(gateway, gateway_module)
    else:
        def baseline_usage():
            return None

    def require_scope(_attempt):
        if _scope.get() is None:
            raise BudgetExceeded("missing_evaluation_scope")

    gateway.before_transport = require_scope
    approval_operator = ApprovalOperator(app, budget, marker.get("output") or marker["instance"])

    async def respond(scope, receive, send, body, status=200):
        await JSONResponse(body, status_code=status)(scope, receive, send)

    async def application(scope, receive, send):
        if scope["type"] == "lifespan":
            return await app(scope, receive, send)
        if scope["type"] != "http":
            return
        request = Request(scope, receive)
        token = request.headers.get("x-experiment-token", "")
        if not hmac.compare_digest(token, marker["token"]):
            return await respond(scope, receive, send, {"error": "evaluation_token_required"}, 403)
        path = scope["path"]
        batch = request.headers.get("x-experiment-batch", "")
        attempt = request.headers.get("x-experiment-attempt", "")
        if path.startswith(CONTROL + "/"):
            if await approval_operator.handle(request, receive, send, batch, attempt):
                return
            try:
                if path == f"{CONTROL}/status" and request.method == "GET":
                    result = {"instance": marker["instance"], "stage": marker["stage"], "code": code,
                              "profiles": profiles, "attempt_cap": budget.attempt_cap}
                    if install_fault is not None:
                        result["install_fault_source_hash"] = install_fault.source_hash
                elif path == f"{CONTROL}/budget" and request.method == "GET":
                    result = budget.summary()
                elif path.startswith(f"{CONTROL}/attempts/") and request.method == "GET":
                    result = budget.for_attempt(path.rsplit("/", 1)[-1])
                elif path == f"{CONTROL}/begin" and request.method == "POST":
                    payload = await request.json()
                    limits = Limits(**payload["limits"], attempt_cap=MAX_ATTEMPT_CAP)
                    batch = budget.begin(limits, smoke=payload["smoke"] is True)
                    result = {"batch": batch, "remaining": budget.remaining(batch)}
                elif path == f"{CONTROL}/finish" and request.method == "POST":
                    payload = await request.json()
                    budget.finish(batch, successful=payload["successful"] is True)
                    result = budget.summary()
                else:
                    return await respond(scope, receive, send, {"error": "not_found"}, 404)
            except (BudgetExceeded, KeyError, TypeError, ValueError) as exc:
                return await respond(scope, receive, send, {"error": str(exc) if isinstance(exc, BudgetExceeded)
                                                            else "invalid_evaluation_request"}, 409)
            return await respond(scope, receive, send, result)

        remaining = budget.remaining(batch)
        if not _ATTEMPT.fullmatch(attempt) or not _ALLOW.match(path) or remaining <= 0:
            return await respond(scope, receive, send, {"error": "evaluation_scope_invalid"}, 403)
        if path.startswith("/repro/") and request.method != "GET" and not approval_operator.can_mutate_repro(path, attempt):
            return await respond(scope, receive, send, {"error": "repro_attempt_scope_invalid"}, 403)
        if path.rstrip("/") == "/repro/sources/preview" and request.method == "POST":
            preview_receive = await _reviewed_preview_receive(request, marker.get("output"))
            if preview_receive is None:
                return await respond(scope, receive, send, {"error": "reviewed_fixture_source_required"}, 403)
            receive = preview_receive

        # The context also follows child tasks created by the production route. Track each send in
        # its own asyncio task so parallel nested work cannot associate the wrong response.
        active: ContextVar[tuple[int, tuple[float, float, float] | None] | None] = ContextVar(
            "experiment_transport", default=None,
        )

        def guard(_attempt):
            info = request_meta() or {}
            price = _price(info["provider"], info["model_name"]) if info else None
            estimate = None
            if price and isinstance(info.get("max_tokens"), int) and isinstance(info.get("input_bytes"), int):
                prompt_price, cache_price, output_price = price
                # UTF-8 bytes plus framing headroom deliberately overestimate ordinary text token counts.
                estimate = (info["input_bytes"] + 256) * max(prompt_price, cache_price) + info["max_tokens"] * output_price
            reservation = budget.reserve(batch, attempt, current_call_site(), estimated_ceiling=estimate)
            active.set((reservation, price))
            push_report_timeout_cap(budget.remaining(batch))

        def observer(phase, _attempt):
            reservation = active.get()
            if phase != "start" and reservation is not None:
                transport, price = reservation
                meta = current_provider_meta() or {}
                usage = meta.get("token_usage") or baseline_usage()
                budget.record(transport, phase, usage=usage, cost=_cost_estimate(price, usage))
                active.set(None)

        scope_token = _scope.set((batch, attempt))
        guard_token = push_transport_guard(guard)
        observer_token = push_transport_observer(observer)
        timeout_token = push_report_timeout_cap(remaining)
        try:
            await app(scope, receive, approval_operator.bind_run_response(path, request.method, batch, attempt, send))
        finally:
            reset_report_timeout_cap(timeout_token)
            reset_transport_observer(observer_token)
            reset_transport_guard(guard_token)
            _scope.reset(scope_token)

    return application


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--app-root", type=Path, default=API_ROOT)
    parser.add_argument("--port", type=int, default=18120)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--attempt-cap", type=int, default=DEFAULT_ATTEMPT_CAP,
                        help="approved shared transport attempt ceiling for this evaluation launcher (240–360)")
    parser.add_argument("--workspace-root", type=Path, help="dedicated Windows evaluation workspace directory")
    parser.add_argument("--install-fault-source-hash", help="enable the reviewed Windows local installer fault fixture")
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535 or args.port == 8000:
        parser.error("choose an isolated loopback port other than 8000")
    if not DEFAULT_ATTEMPT_CAP <= args.attempt_cap <= MAX_ATTEMPT_CAP:
        parser.error("--attempt-cap must be between 240 and 360")
    out, app_root = args.out.absolute(), args.app_root.resolve()
    stage = out.name.split("-", 1)[0]
    if args.install_fault_source_hash and (stage != "after" or sys.platform != "win32"):
        parser.error("the installer fault fixture requires a Windows after run")
    if args.install_fault_source_hash and not re.fullmatch(r"[0-9a-f]{64}", args.install_fault_source_hash):
        parser.error("fault injection requires a reviewed source SHA-256")
    try:
        workspace = _configure(app_root, out, workspace=args.workspace_root)
        install_fault = (InstallFault(args.install_fault_source_hash, workspace, out / "install-faults.jsonl")
                         if args.install_fault_source_hash else None)
    except ValueError as exc:
        parser.error(str(exc))
    from mo_api.main import app
    import uvicorn

    budget = Budget(out.parent / "shared-budget.sqlite3", attempt_cap=args.attempt_cap)
    marker = {"instance": uuid.uuid4().hex, "token": uuid.uuid4().hex,
              "base_url": f"http://127.0.0.1:{args.port}", "stage": stage, "output": str(out)}
    wrapped = wrap_app(app, budget, marker, code_identity(app_root), install_fault=install_fault)
    marker_path = out / "isolated-server.json"
    marker_path.write_text(json.dumps(marker), encoding="utf-8")
    try:
        uvicorn.run(wrapped, host="127.0.0.1", port=args.port, access_log=False)
    finally:
        if marker_path.exists() and json.loads(marker_path.read_text(encoding="utf-8")) == marker:
            marker_path.unlink()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
