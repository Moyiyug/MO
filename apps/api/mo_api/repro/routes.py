"""HTTP surface of the reproduction workbench (mounted only when the agent kernel is on)."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse

from .service import ReproError, get_repro_service

router = APIRouter(prefix="/repro", tags=["repro"])


def _err(exc: ReproError, status: int = 400) -> JSONResponse:
    code = 404 if exc.code == "RUN_NOT_FOUND" else (409 if exc.code in ("RUN_BUSY", "NOT_WAITING", "RUN_DONE", "RUN_STALE") else status)
    return JSONResponse(status_code=code, content={"error": exc.code, "message": str(exc)})


@router.get("/runs")
def list_runs() -> dict:
    from ..kernel.runs import workspace_root
    from ..kernel.workspace_root import resolve

    return {"workspace_root_configured": workspace_root() is not None, "workspace_root": resolve().to_dict(),
            "items": get_repro_service().list()}


@router.post("/workspace-root/repair")
def repair_workspace_root(body: dict):
    """dsh-style ACL repair of the configured root. Requires ``confirm: true`` and the exact
    configured path (so a stale page cannot repair something else); dry_run returns the plan."""
    import sys

    from ..kernel.sandbox import win_acl_repair
    from ..kernel.workspace_root import resolve

    info = resolve()
    if not info.fallback or not info.configured:
        return JSONResponse(status_code=409, content={"error": "NOT_NEEDED", "message": "当前工作区根无需修复"})
    root = str(Path(info.configured).resolve())
    if str(body.get("path") or "") not in (info.configured, root):
        return JSONResponse(status_code=400, content={"error": "PATH_MISMATCH", "message": "只能修复已配置的工作区根"})
    if body.get("dry_run"):
        return {"root": root, "plan": win_acl_repair.plan(root)}
    if body.get("confirm") is not True:
        return JSONResponse(status_code=400, content={"error": "CONFIRM_REQUIRED", "message": "需要你明确确认"})
    if not sys.platform.startswith("win"):
        return JSONResponse(status_code=409, content={"error": "NOT_WINDOWS", "message": "只在 Windows 上可用"})
    result = win_acl_repair.repair(root)
    return {**result.to_dict(), "workspace_root": resolve().to_dict()}


@router.post("/runs")
async def create_run(body: dict):
    try:
        run = await get_repro_service().create(
            str(body.get("repo_url", "")), paper_ref=(body.get("paper_ref") or None), notes=str(body.get("notes") or ""),
            mode=str(body.get("mode") or "reproduce"), notebook_id=body.get("notebook_id") or None)
    except ReproError as exc:
        return _err(exc)
    return run.to_dict(full=True)


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    try:
        return get_repro_service().get(run_id).to_dict(full=True)
    except ReproError as exc:
        return _err(exc)


@router.post("/runs/{run_id}/answers")
async def answer(run_id: str, body: dict):
    try:
        run = await get_repro_service().answer(run_id, dict(body.get("answers") or {}))
    except ReproError as exc:
        return _err(exc)
    return run.to_dict(full=True)


@router.post("/runs/{run_id}/continue")
async def cont(run_id: str, body: dict):
    try:
        run = await get_repro_service().continue_(run_id, str(body.get("text") or ""))
    except ReproError as exc:
        return _err(exc)
    return run.to_dict(full=True)


@router.post("/runs/{run_id}/cancel")
def cancel(run_id: str):
    if not get_repro_service().cancel(run_id):
        return JSONResponse(status_code=409, content={"error": "RUN_NOT_RUNNING"})
    return {"ok": True}


@router.get("/runs/{run_id}/report", response_class=PlainTextResponse)
def report(run_id: str):
    try:
        run = get_repro_service().get(run_id)
    except ReproError as exc:
        return _err(exc)
    if not run.report_md:
        return JSONResponse(status_code=404, content={"error": "NO_REPORT"})
    return PlainTextResponse(run.report_md, media_type="text/markdown; charset=utf-8")
