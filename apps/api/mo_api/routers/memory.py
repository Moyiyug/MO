"""Settings → 记忆：list / search / edit / delete / restore long-term memories (local only)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..memory.service import MemoryError_, get_memory_service
from .settings import require_local

router = APIRouter(prefix="/api/memory", tags=["memory"], dependencies=[Depends(require_local)])


def _err(exc: MemoryError_) -> JSONResponse:
    return JSONResponse(status_code=404 if exc.code == "NOT_FOUND" else 422,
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
