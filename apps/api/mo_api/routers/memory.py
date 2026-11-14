"""Settings → 记忆：list / search / edit / delete / restore long-term memories (local only)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..memory.research import ResearchMemory
from ..memory.service import MemoryError_, get_memory_service
from .settings import require_local

router = APIRouter(prefix="/api/memory", tags=["memory"], dependencies=[Depends(require_local)])


def _err(exc: MemoryError_) -> JSONResponse:
    status = {"NOT_FOUND": 404, "MEMORY_CHANGED": 409, "MEMORY_READ_ONLY": 409}.get(exc.code, 422)
    return JSONResponse(status_code=status,
                        content={"error": exc.code, "detail": str(exc)})


class CreateBody(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    scope: Literal["user", "notebook", "project"] = "user"
    scope_id: str | None = None
    kind: Literal["preference", "fact", "episode", "procedure"] = "fact"


class EditBody(BaseModel):
    content: str | None = Field(default=None, max_length=2000)
    kind: Literal["preference", "fact", "episode", "procedure"] | None = None


class SettingsBody(BaseModel):
    retrieval: bool | None = None
    auto_extract: bool | None = None
    confirm_user_scope: bool | None = None


class ResearchPreferenceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=600)


class ResearchMemoryEditBody(ResearchPreferenceBody):
    revision: str = Field(min_length=1, max_length=60)


@router.get("/research/{cid}")
def list_research_memory(cid: str):
    try:
        return ResearchMemory(get_memory_service()).current_view(cid)
    except MemoryError_ as exc:
        return _err(exc)


@router.post("/research/{cid}", status_code=201)
def set_research_preference(cid: str, body: ResearchPreferenceBody):
    try:
        return ResearchMemory(get_memory_service()).set_preference(cid, body.content)
    except MemoryError_ as exc:
        return _err(exc)


@router.patch("/research/{cid}/{item_id}")
def edit_research_memory(cid: str, item_id: str, body: ResearchMemoryEditBody):
    try:
        return ResearchMemory(get_memory_service()).edit(cid, item_id, body.content, body.revision)
    except MemoryError_ as exc:
        return _err(exc)


@router.delete("/research/{cid}/{item_id}")
def forget_research_memory(cid: str, item_id: str, revision: str = Query(min_length=1, max_length=60)):
    try:
        ResearchMemory(get_memory_service()).forget(cid, item_id, revision)
    except MemoryError_ as exc:
        return _err(exc)
    return {"ok": True}


@router.get("")
def list_memories(scope: str | None = None, q: str | None = None, status: str = "active") -> dict[str, Any]:
    svc = get_memory_service()
    return {"items": svc.list(scope=scope, q=q, status=status), "settings": svc.settings()}


@router.post("")
def create_memory(body: CreateBody):
    try:
        r = get_memory_service().remember(body.content, scope=body.scope, scope_id=body.scope_id,
                                          kind=body.kind, actor="user", source_ref="user:memory_page")
    except MemoryError_ as exc:
        return _err(exc)
    return {"op": r.op, "item": r.item, "replaced": r.replaced}


@router.patch("/{item_id}")
def edit_memory(item_id: str, body: EditBody):
    try:
        return get_memory_service().edit(item_id, content=body.content, kind=body.kind)
    except MemoryError_ as exc:
        return _err(exc)


@router.delete("/{item_id}")
def delete_memory(item_id: str):
    try:
        get_memory_service().delete(item_id)
    except MemoryError_ as exc:
        return _err(exc)
    return {"ok": True}


@router.post("/{item_id}/restore")
def restore_memory(item_id: str):
    try:
        return get_memory_service().restore(item_id)
    except MemoryError_ as exc:
        return _err(exc)


class ConfirmBody(BaseModel):
    content: str | None = Field(default=None, max_length=2000)


@router.post("/{item_id}/confirm")
def confirm_memory(item_id: str, body: ConfirmBody | None = None):
    try:
        r = get_memory_service().confirm(item_id, content=body.content if body else None)
    except MemoryError_ as exc:
        return _err(exc)
    return {"op": r.op, "item": r.item, "replaced": r.replaced}


@router.post("/{item_id}/reject")
def reject_memory(item_id: str):
    try:
        return get_memory_service().reject(item_id)
    except MemoryError_ as exc:
        return _err(exc)


@router.post("/{item_id}/revert")
def revert_memory(item_id: str):
    try:
        return get_memory_service().revert(item_id)
    except MemoryError_ as exc:
        return _err(exc)


@router.get("/{item_id}/audit")
def memory_audit(item_id: str) -> dict[str, Any]:
    return {"items": get_memory_service().audit(item_id)}


@router.get("/settings/current")
def read_settings() -> dict[str, bool]:
    return get_memory_service().settings()


@router.put("/settings/current")
def put_settings(body: SettingsBody) -> dict[str, bool]:
    return get_memory_service().save_settings(retrieval=body.retrieval, auto_extract=body.auto_extract,
                                              confirm_user_scope=body.confirm_user_scope)
