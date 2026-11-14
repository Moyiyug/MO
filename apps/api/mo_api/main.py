"""FastAPI 应用入口。

装配：CORS、lifespan(init_db)、统一异常处理、路由注册。
异常响应不泄露 key / 绝对路径 / 堆栈 / token（参见 mo-backend 规则）。
"""

from __future__ import annotations

import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Windows: asyncio.create_subprocess_exec 需要 ProactorEventLoop
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from dotenv import load_dotenv
from fastapi import FastAPI, Request, status

# 在 Settings 加载前将 .env 全部键值注入 os.environ
# ——确保 ProfileStore.resolve_api_key() 能读到 DEEPSEEK_API_KEY 等
_ENV_FILE = Path(__file__).resolve().parent.parent.parent.parent / ".env"
load_dotenv(_ENV_FILE)
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from .models.problem import ProblemError
from .adapters.model_gateway.gateway import ModelCallError, ModelConfigError
from .routers import memory as memory_router
from .routers import (
    artifacts,
    comparison,
    conversations,
    demo,
    decisions,
    events,
    learning_preferences,
    network_settings,
    meta,
    models,
    notebooks,
    plans,
    proposals,
    report,
    repos_evidence,
    research,
    settings as settings_router,
    tasks,
)
from .services.api_key_store import get_api_key_store
from .services.demo_service import DemoService
from .services.conversation_service import (
    AgentConversationError,
    get_conversation_service,
)
from .services.event_bus import get_event_bus
from .services.execution_service import get_execution_service
from .services.report_v3_regeneration import ReportV3Error
from .storage.db import init_db

logger = logging.getLogger("mo_api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    try:
        # Keys saved in Settings override .env / launch environment (see api_key_store).
        get_api_key_store().apply_all()
    except Exception:  # noqa: BLE001 - a broken key store must not stop the API
        logger.warning("API key store could not be applied; using environment keys")
    app.state.event_bus = get_event_bus()
    app.state.execution_service = get_execution_service()
    app.state.conversation_service = get_conversation_service()
    settings = get_settings()
    if settings.demo_mode:
        from sqlmodel import Session

        from .storage.db import get_engine

        with Session(get_engine()) as session:
            await DemoService(session).seed_demo_task()
    await app.state.execution_service.reconcile_startup()
    await app.state.conversation_service.reconcile_startup()
    from .kernel.flags import kernel_enabled

    if kernel_enabled():
        from .kernel.sandbox.platform import capability_report
        from .kernel.workspace_root import initialize_auto_repair

        await asyncio.to_thread(initialize_auto_repair)
        cap = capability_report()
        app.state.sandbox_capability = cap
        logger.info("agent kernel sandbox capability: %s", cap.to_dict())
    backup_task = asyncio.create_task(_daily_db_backup())
    try:
        yield
    finally:
        backup_task.cancel()


async def _daily_db_backup() -> None:
    """Checks every 6 h; ``backup_sqlite`` writes at most one snapshot per UTC day."""
    import os

    from .storage.db import backup_sqlite, get_engine, sqlite_db_path

    settings = get_settings()
    if settings.db_backup_keep <= 0:
        return
    while True:
        try:
            engine = get_engine()
            path = sqlite_db_path(engine)
            if path:
                target_dir = settings.db_backup_dir or os.path.join(os.path.dirname(os.path.abspath(path)), "backups")
                await asyncio.to_thread(backup_sqlite, engine, target_dir, keep=settings.db_backup_keep)
        except Exception:  # noqa: BLE001 - a failed backup must never take the API down
            logger.warning("daily database backup failed", exc_info=True)
        await asyncio.sleep(6 * 3600)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="MO API", version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_origin_regex=settings.cors_allow_origin_regex or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(ModelConfigError)
    async def _model_config_handler(request: Request, exc: ModelConfigError):
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"error": "model_config_error", "detail": str(exc)},
        )

    @app.exception_handler(ModelCallError)
    async def _model_call_handler(request: Request, exc: ModelCallError):
        logger.warning("model call error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"error": "model_call_error", "detail": str(exc)},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError):
        # jsonable_encoder 安全处理 errors 中的 ctx（可能含异常对象）
        return JSONResponse(
            status_code=422,
            content=jsonable_encoder(
                {"error": "validation_error", "detail": exc.errors()}
            ),
        )

    @app.exception_handler(ReportV3Error)
    async def _report_v3_error_handler(request: Request, exc: ReportV3Error):
        content: dict[str, object] = {
            "error": exc.code,
            "detail": exc.message,
        }
        if exc.issue_codes:
            content["issue_codes"] = exc.issue_codes
        content["next_action"] = exc.next_action
        return JSONResponse(status_code=exc.status_code, content=content)

    @app.exception_handler(AgentConversationError)
    async def _agent_conversation_error_handler(
        request: Request, exc: AgentConversationError
    ):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.code,
                "detail": exc.message,
                "resolution": exc.resolution,
                "retryable": exc.retryable,
            },
        )

    @app.exception_handler(ProblemError)
    async def _problem_handler(request: Request, exc: ProblemError):
        return JSONResponse(
            status_code=exc.problem.status,
            content=exc.problem.model_dump(),
            media_type="application/problem+json",
        )

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception):
        # 记录完整堆栈到服务端日志，但对外只返回通用信息（不泄密）
        logger.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": "internal_error", "detail": "internal server error"},
        )

    from .kernel.flags import kernel_enabled

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        # "kernel" lets the web app skip /kernel/* probes when MO_AGENT_KERNEL is off.
        return {"status": "ok", "kernel": "on" if kernel_enabled() else "off"}

    if kernel_enabled():  # MO_AGENT_KERNEL off => no new routes (legacy surface unchanged)

        @app.get("/kernel/sandbox", tags=["meta"])
        def kernel_sandbox() -> dict:
            from .kernel.sandbox.platform import capability_report

            from .kernel.permissions.egress import ENFORCEMENT as NET_ENFORCEMENT
            from .kernel.permissions.network import DEFAULT_WHITELIST

            return {**capability_report().to_dict(), "network": {
                "mode": "whitelist", "enforcement": NET_ENFORCEMENT,
                "whitelist": list(DEFAULT_WHITELIST)}}

        @app.get("/kernel/sessions/{session_id}/subagents", tags=["meta"])
        def kernel_session_subagents(session_id: str):
            """Subagent start/progress/end events from the parent's JSONL (UI timeline)."""
            from .kernel.session.store import SessionStore
            from .kernel.subagents import ui_events

            try:
                return {"items": ui_events(SessionStore(fsync=False).read(session_id))}
            except ValueError:
                return JSONResponse(status_code=400, content={"error": "BAD_SESSION_ID"})

        @app.get("/kernel/approvals", tags=["meta"])
        def kernel_approvals(session_id: str | None = None) -> dict:
            from .kernel.permissions.broker import get_broker

            return {"items": get_broker().list(session_id)}

        @app.post("/kernel/approvals/{approval_id}", tags=["meta"])
        def kernel_answer_approval(approval_id: str, body: dict):
            from .kernel.permissions.broker import get_broker

            try:
                ok = get_broker().resolve(approval_id, str(body.get("outcome", "")))
            except ValueError:
                return JSONResponse(status_code=400, content={"error": "BAD_OUTCOME"})
            if not ok:
                return JSONResponse(status_code=404, content={"error": "APPROVAL_NOT_PENDING"})
            return {"ok": True}

        @app.get("/kernel/approvals/stream", tags=["meta"])
        async def kernel_approvals_stream(session_id: str | None = None):
            """SSE: pushes the pending-approval list whenever it changes (replaces 2 s polling)."""
            import asyncio as _asyncio
            import json as _json

            from fastapi.responses import StreamingResponse

            from .kernel.permissions.broker import get_broker

            async def events():
                last = None
                idle = 0
                while True:
                    items = get_broker().list(session_id)
                    body = _json.dumps({"items": items}, ensure_ascii=False)
                    if body != last:
                        last, idle = body, 0
                        yield f"event: approvals\ndata: {body}\n\n"
                    else:
                        idle += 1
                        if idle % 30 == 0:
                            yield ": keepalive\n\n"
                    await _asyncio.sleep(0.5)

            return StreamingResponse(events(), media_type="text/event-stream",
                                     headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

        @app.get("/kernel/runs", tags=["meta"])
        def kernel_runs() -> dict:
            from .kernel.runs import get_run_service, workspace_root

            from .kernel.workspace_root import resolve as _root_info

            svc = get_run_service()
            return {"workspace_root_configured": workspace_root() is not None,
                    "workspace_root": _root_info().to_dict(),
                    "workspaces": svc.list_workspaces(),
                    "items": [r.to_dict() for r in sorted(svc.runs.values(), key=lambda r: -r.started)]}

        @app.post("/kernel/runs", tags=["meta"])
        async def kernel_start_run(body: dict):
            from .kernel.runs import RunError, get_run_service

            try:
                run = await get_run_service().start(str(body.get("workspace", "")), str(body.get("prompt", "")))
            except RunError as exc:
                return JSONResponse(status_code=400, content={"error": exc.code, "message": str(exc)})
            return run.to_dict()

        @app.get("/kernel/runs/{session_id}", tags=["meta"])
        def kernel_get_run(session_id: str):
            from .kernel.runs import get_run_service

            run = get_run_service().runs.get(session_id)
            if run is None:
                return JSONResponse(status_code=404, content={"error": "RUN_NOT_FOUND"})
            return run.to_dict()

        @app.post("/kernel/runs/{session_id}/cancel", tags=["meta"])
        def kernel_cancel_run(session_id: str):
            from .kernel.runs import get_run_service

            if not get_run_service().cancel(session_id):
                return JSONResponse(status_code=404, content={"error": "RUN_NOT_RUNNING"})
            return {"ok": True}

        from .repro.routes import router as repro_router

        app.include_router(repro_router)

        @app.get("/kernel/sessions/{session_id}/callgraph", tags=["meta"])
        def kernel_session_callgraph(session_id: str):
            """Runtime call-path layer replayed from the session's JSONL log (plan task 3.4)."""
            from .kernel.session.store import SessionStore
            from .services.notebook_callgraph import runtime_layer

            try:
                events = list(SessionStore(fsync=False).read(session_id))
            except ValueError:
                return JSONResponse(status_code=400, content={"error": "BAD_SESSION_ID"})
            graph = runtime_layer(events)
            if graph is None:
                return JSONResponse(status_code=404, content={"error": "NO_RUNTIME_TRACE"})
            return graph

    app.include_router(tasks.router)
    app.include_router(conversations.router)
    app.include_router(notebooks.router)
    app.include_router(artifacts.router)
    app.include_router(plans.router)
    app.include_router(proposals.router)
    app.include_router(events.router)
    app.include_router(meta.router)
    app.include_router(models.router)
    app.include_router(settings_router.router)
    app.include_router(learning_preferences.router)
    app.include_router(network_settings.router)
    app.include_router(memory_router.router)
    app.include_router(repos_evidence.router)
    app.include_router(report.router)
    app.include_router(decisions.router)
    app.include_router(comparison.router)
    app.include_router(research.router)
    app.include_router(demo.router)
    return app


app = create_app()
