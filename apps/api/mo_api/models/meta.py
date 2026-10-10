"""Read-only server defaults exposed to the task form."""

from __future__ import annotations

from pydantic import BaseModel

from .task import TaskPermissions


class MetaDefaultsResponse(BaseModel):
    permissions: TaskPermissions
