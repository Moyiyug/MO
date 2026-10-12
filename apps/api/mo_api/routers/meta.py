"""Read-only product defaults."""

from __future__ import annotations

from fastapi import APIRouter

from ..models.meta import MetaDefaultsResponse
from ..models.task import default_task_permissions

router = APIRouter(prefix="/api/meta", tags=["meta"])


@router.get("/defaults", response_model=MetaDefaultsResponse)
def get_defaults() -> MetaDefaultsResponse:
    return MetaDefaultsResponse(permissions=default_task_permissions())
