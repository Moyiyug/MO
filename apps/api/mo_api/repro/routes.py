"""HTTP surface of the reproduction workbench (mounted only when the agent kernel is on)."""

from __future__ import annotations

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
