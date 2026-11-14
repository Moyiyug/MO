"""HTTP surface of the reproduction workbench (mounted only when the agent kernel is on)."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Request, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..models.experiment_design import ExperimentDesign, ExperimentReview
from ..routers.settings import require_local
from .bundle import build_bundle
from .contracts import ApprovalMode, VerificationTarget
from .capabilities import Action, RequiredInput, capabilities
from .persistence import read_verified_log
from .public_view import public_log_text, public_run_summary, public_run_view
from .service import ReproError, get_repro_service
from .sources import SourceError

class ReproRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def validate(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                fields = [{k: error[k] for k in ("loc", "type")} for error in exc.errors()]
                return JSONResponse(status_code=422, content={"error": "INVALID_REQUEST",
                                    "detail": "复现请求格式无效", "fields": fields})

        return validate


router = APIRouter(prefix="/repro", tags=["repro"], route_class=ReproRoute)


def _view(run, *, verify_live_evidence=False):
    data = public_run_view(run, verify_live_evidence=verify_live_evidence)
    return {**data, **capabilities(run, data)}


class SourcePreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str | None = Field(None, min_length=1, max_length=4000)
    repo_url: str | None = Field(None, min_length=1, max_length=2000)

    @model_validator(mode="after")
    def one_source(self):
        if (self.path is None) == (self.repo_url is None):
            raise ValueError("provide exactly one source")
        return self


class SourceImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class CreateRunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")
    repo_url: str | None = Field(None, max_length=2000)
    paper_ref: str | None = Field(None, max_length=2000)
    notes: str = Field("", max_length=10000)
    mode: Literal["reproduce", "diagnose"] = "reproduce"
    approval_mode: ApprovalMode | None = None
    propose_minimum: bool = False
    notebook_id: str | None = None
    verification_target: VerificationTarget | None = None
    experiment_design: ExperimentDesign | None = None


class PlanBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_version: int = Field(ge=1)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class DesignRevisionBody(PlanBinding):
    request_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,100}$')
    experiment_design: ExperimentDesign


class ContinueBody(BaseModel):
    model_config = ConfigDict(extra='ignore')  # Older clients may send extra fields.
    text: str = Field('', max_length=10000)
    client_request_id: str | None = Field(None, pattern=r'^[A-Za-z0-9_-]{1,100}$')


class RequestReceipt(BaseModel):
    request_id: str
    action: Literal['continue', 'revise_design']
    source_run_id: str
    run_id: str
    round: int | None


class RequestReceiptResponse(BaseModel):
    receipt: RequestReceipt | None


class PlanResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    version: int
    hash: str
    source_id: str
    source_manifest_hash: str
    environment: dict
    target: dict | None
    authorization: dict
    blockers: list[str]
    experiment_design: ExperimentDesign | None = Field(None, exclude_if=lambda value: value is None)
    experiment_review: ExperimentReview | None = Field(None, exclude_if=lambda value: value is None)


class SourceResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    preview_id: str | None = None
    source_id: str | None = None
    manifest_hash: str
    display_name: str
    entries: list[dict]
    total_bytes: int


class RunResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    project_id: str
    status: str
    readonly: bool = False
    plan: PlanResponse | None = None
    preflight: dict | None = None
    allowed_actions: list[Action] = Field(default_factory=list)
    required_inputs: list[RequiredInput] = Field(default_factory=list)
    request_receipt: RequestReceipt | None = Field(None, exclude_if=lambda value: value is None)


def _err(exc: ReproError | SourceError, status: int = 400) -> JSONResponse:
    if exc.code in {"RUN_NOT_FOUND", "SOURCE_NOT_FOUND"}:
        status = 404
    elif exc.code in {"PLAN_BLOCKED", "REQUEST_CONFLICT", "RUN_BUSY", "NOT_WAITING", "RUN_DONE", "RUN_STALE", "PLAN_MISMATCH",
                      "EXPERIMENT_DESIGN_BLOCKED", "EXPERIMENT_DESIGN_NEEDS_INFORMATION",
                      "PLAN_NOT_APPROVED", "RECOVERY_UNSAFE", "SOURCE_CHANGED", "SOURCE_PREVIEW_INVALID",
                      "WORKSPACE_ENV_UNAVAILABLE", "WORKSPACE_ENV_INCOMPATIBLE", "WORKSPACE_DEPENDENCIES_UNVERIFIED",
                      "HOST_PYTHON_REPROBE_REQUIRED",
                      "SCALE_ANSWER_REQUIRED", "INSTALL_RECOVERY_ANSWER_REQUIRED", "INSTALL_RECOVERY_PLAN_REQUIRED",
                      "EXECUTION_POLICY_UNSUPPORTED", "RESEARCH_BUDGET_EXHAUSTED", "RESEARCH_PLAN_SCOPED", "RESEARCH_EVALUATION_REUSED"}:
        status = 409
    return JSONResponse(status_code=status, content={"error": exc.code, "message": str(exc), "detail": str(exc)})


@router.get("/runs")
def list_runs(limit: int = Query(25, ge=1, le=100), cursor: str | None = Query(None, max_length=2000),
              q: str = Query('', max_length=500), status: Literal['pending', 'preparing', 'running', 'needs_user',
                  'blocked', 'done', 'failed', 'cancelled', 'stale', 'awaiting_approval', 'approved', 'interrupted'] | None = None):
    from ..kernel.runs import workspace_root
    from ..kernel.workspace_root import auto_repair_enabled, resolve

    from .history import page, InvalidCursor
    try:
        result = page(get_repro_service().list(), limit=limit, cursor=cursor, q=q, status=status)
    except InvalidCursor as exc:
        return _err(ReproError('INVALID_CURSOR', str(exc)))
    return {"workspace_root_configured": workspace_root() is not None,
            "workspace_root": {**resolve().to_dict(), "auto_repair": auto_repair_enabled()},
            **result, "items": [public_run_summary(item) for item in result['items']]}


@router.post("/workspace-root/repair", dependencies=[Depends(require_local)])
def repair_workspace_root(body: dict):
    """dsh-style ACL repair of the configured root. Requires ``confirm: true`` and the exact
    configured path (so a stale page cannot repair something else); dry_run returns the plan."""
    import sys

    from ..kernel.sandbox import win_acl_repair
    from ..kernel.workspace_root import AutoRepairError, auto_repair_enabled, resolve, set_auto_repair

    info = resolve()
    if "auto_repair" in body:
        if body.get("confirm") is not True or type(body["auto_repair"]) is not bool or body.get("dry_run"):
            return _err(ReproError("CONFIRM_REQUIRED", "请确认是否允许服务启动时自动修复配置目录。"))
        try:
            set_auto_repair(body["auto_repair"], str(body.get("path") or ""))
        except AutoRepairError:
            return _err(ReproError("WORKSPACE_AUTO_REPAIR_UNAVAILABLE", "无法保存自动修复设置，请核对配置目录和服务账号。"))
        return {"ok": True, "workspace_root": {**info.to_dict(), "auto_repair": auto_repair_enabled()}}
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


@router.post("/sources/preview", response_model=SourceResponse, response_model_exclude_none=True)
async def preview_source(body: SourcePreviewBody):
    try:
        sources = get_repro_service().sources()
        if body.path is not None:
            return await asyncio.to_thread(sources.preview, body.path)
        return await asyncio.to_thread(sources.preview_https, body.repo_url)
    except (ReproError, SourceError) as exc:
        return _err(exc)


@router.post("/sources/import", response_model=SourceResponse, response_model_exclude_none=True)
async def import_source(body: SourceImportBody):
    try:
        return await asyncio.to_thread(get_repro_service().sources().import_source, body.preview_id, body.manifest_hash)
    except (ReproError, SourceError) as exc:
        return _err(exc)


@router.post("/runs", response_model=RunResponse)
async def create_run(body: CreateRunBody):
    options = body.model_dump(exclude={"source_id", "repo_url", "experiment_design", "approval_mode"})
    try:
        svc = get_repro_service()
        if body.source_id:
            if body.repo_url:
                return _err(ReproError("AMBIGUOUS_SOURCE", "请只提供一种复现来源"))
            run = await svc.create_planned(body.source_id, experiment_design=body.experiment_design,
                                           approval_mode=body.approval_mode, **options)
        else:
            if options.pop("propose_minimum"):
                return _err(ReproError("AMBIGUOUS_SOURCE", "请先导入来源快照再生成最小验证方案。"))
            if body.approval_mode is not None:
                return _err(ReproError("BAD_APPROVAL_MODE", "请先导入来源快照再设置命令审批方式。"))
            if body.experiment_design is not None:
                return _err(ReproError("BAD_EXPERIMENT_DESIGN", "请先导入来源快照以核对实验设计。"))
            run = await svc.create(body.repo_url or "", **options)
    except (ReproError, SourceError) as exc:
        return _err(exc)
    return _view(run)


@router.post("/runs/{run_id}/plan/approve", response_model=RunResponse)
async def approve_plan(run_id: str, body: PlanBinding):
    try:
        run = await asyncio.to_thread(get_repro_service().approve, run_id, body.plan_version, body.plan_hash)
    except ReproError as exc:
        return _err(exc)
    return _view(run)


@router.post("/runs/{run_id}/plan/revise-environment", response_model=RunResponse)
async def revise_environment(run_id: str, body: PlanBinding):
    try:
        run = await get_repro_service().revise_environment(run_id, body.plan_version, body.plan_hash)
    except (ReproError, SourceError) as exc:
        return _err(exc)
    return _view(run)


@router.post("/runs/{run_id}/execute", response_model=RunResponse)
async def execute_plan(run_id: str, body: PlanBinding):
    try:
        run = await get_repro_service().execute(run_id, body.plan_version, body.plan_hash)
    except ReproError as exc:
        return _err(exc)
    return _view(run)


@router.post('/runs/{run_id}/plan/revise-design', response_model=RunResponse)
async def revise_design(run_id: str, body: DesignRevisionBody):
    try:
        svc = get_repro_service()
        run = await svc.revise_design(run_id, body.plan_version, body.plan_hash, body.experiment_design, body.request_id)
        return {**_view(run), 'request_receipt': svc.request_receipt(run_id, body.request_id)}
    except (ReproError, SourceError) as exc:
        return _err(exc)


@router.get('/runs/{run_id}/requests/{request_id}', response_model=RequestReceiptResponse)
def request_receipt(run_id: str, request_id: str):
    try:
        svc = get_repro_service()
        svc.get(run_id)
        return {'receipt': svc.request_receipt(run_id, request_id)}
    except ReproError as exc:
        return _err(exc)


@router.post("/runs/{run_id}/recover", response_model=RunResponse)
async def recover_run(run_id: str, body: PlanBinding):
    try:
        run = await get_repro_service().recover(run_id, body.plan_version, body.plan_hash)
    except (ReproError, SourceError) as exc:
        return _err(exc)
    return _view(run)


@router.get("/runs/{run_id}", response_model=RunResponse)
def get_run(run_id: str):
    try:
        return _view(get_repro_service().get(run_id), verify_live_evidence=True)
    except ReproError as exc:
        return _err(exc)


@router.delete("/runs/{run_id}")
async def delete_run_history(run_id: str):
    try:
        # Serialize the brief transaction and in-process eviction with coroutine execution starts.
        return {"deleted_run_ids": get_repro_service().delete_history(run_id)}
    except ReproError as exc:
        return _err(exc)


@router.post("/runs/{run_id}/answers")
async def answer(run_id: str, body: dict):
    try:
        run = await get_repro_service().answer(run_id, dict(body.get("answers") or {}))
    except ReproError as exc:
        return _err(exc)
    return _view(run)


@router.post("/runs/{run_id}/continue")
async def cont(run_id: str, body: ContinueBody):
    try:
        svc = get_repro_service()
        run = await svc.continue_(run_id, body.text, body.client_request_id)
    except ReproError as exc:
        return _err(exc)
    data = _view(run)
    if body.client_request_id:
        data['request_receipt'] = svc.request_receipt(run_id, body.client_request_id)
    return data


@router.post("/runs/{run_id}/cancel")
async def cancel(run_id: str):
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


@router.get("/runs/{run_id}/bundle")
def bundle(run_id: str):
    svc = get_repro_service()
    try:
        run = svc.get(run_id)
    except ReproError as exc:
        return _err(exc)
    plan = run.to_dict().get("plan")
    source = None
    if plan:
        try:
            source = svc.sources().get(plan["source_id"])
        except (ReproError, SourceError):
            pass
        if source is not None and source["manifest_hash"] != plan["source_manifest_hash"]:
            source = None
    return Response(build_bundle(run, source), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="repro-{run_id}.zip"'})


@router.get("/runs/{run_id}/steps/{step_id}/logs/{stream}", response_class=PlainTextResponse)
def step_log(run_id: str, step_id: str, stream: Literal["stdout", "stderr"]):
    try:
        run = get_repro_service().get(run_id)
    except ReproError as exc:
        return _err(exc)
    steps = run.to_dict(full=True).get("steps") or []
    step = next((entry for entry in steps if entry["id"] == step_id), {})
    ref = (step.get("logs") or {}).get(stream, {})
    data = read_verified_log(run.workspace, step_id, stream, ref, 4 * 1024 * 1024)
    if data is not None:
        body = public_log_text(data.decode("utf-8", "replace")).encode("utf-8")
        return PlainTextResponse(body, headers={"X-Repro-Evidence-SHA256": ref["sha256"],
                                                "X-Repro-View-SHA256": hashlib.sha256(body).hexdigest()})
    return _err(ReproError("EVIDENCE_UNAVAILABLE", "日志不可用或校验失败"), status=404)
