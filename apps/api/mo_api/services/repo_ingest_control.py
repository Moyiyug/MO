"""Admission tickets and execution checkpoints for one ingest attempt."""

from __future__ import annotations

import asyncio
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

from ..models.repo import RepoDigest
from ..storage.repo_snapshot_store import _canonical_bytes
from ..storage.vector_store import RepoVectorError

_REF = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class RepoSnapshotHandle:
    """Persistent snapshot identity. The digest body is not kept on the handle."""

    snapshot_ref: str
    utf8_bytes: int
    file_count: int

    def __post_init__(self) -> None:
        if _REF.fullmatch(self.snapshot_ref) is None:
            raise ValueError("snapshot_ref must be 64 lowercase hex characters")
        if _bad_count(self.utf8_bytes, minimum=1):
            raise ValueError("utf8_bytes must be an int >= 1")
        if _bad_count(self.file_count, minimum=0):
            raise ValueError("file_count must be an int >= 0")


def snapshot_utf8_bytes(digest: RepoDigest) -> int:
    """Trusted size: UTF-8 length of RepoSnapshotStore's canonical JSON."""
    size = len(_canonical_bytes(digest))
    if size < 1:
        raise ValueError("snapshot utf8_bytes must be >= 1")
    return size


class ResidentBudget:
    """One ticket per owner. Replacing your own ticket is forbidden."""

    def __init__(self, max_buffer_bytes: int) -> None:
        if _bad_count(max_buffer_bytes, minimum=1):
            raise ValueError("max_buffer_bytes must be an int >= 1")
        self.max_buffer_bytes = max_buffer_bytes
        self._tickets: dict[str, int] = {}
        self._reserved = 0
        self.max_reserved = 0
        self._waiters = 0
        self._condition = asyncio.Condition()

    @property
    def reserved(self) -> int:
        return self._reserved

    @property
    def ticket_count(self) -> int:
        return len(self._tickets)

    @property
    def waiters(self) -> int:
        return self._waiters

    def _fits(self, size: int) -> bool:
        if size > self.max_buffer_bytes:
            return self._reserved == 0
        return self._reserved + size <= self.max_buffer_bytes

    async def reserve(self, owner: str, size: int) -> None:
        if not isinstance(owner, str) or not owner:
            raise ValueError("owner is required")
        if _bad_count(size, minimum=1):
            raise ValueError("size must be an int >= 1")
        async with self._condition:
            if owner in self._tickets:
                raise ValueError("owner already holds a ticket")
            self._waiters += 1
            try:
                while not self._fits(size):
                    await self._condition.wait()
                if owner in self._tickets:
                    raise ValueError("owner already holds a ticket")
                self._tickets[owner] = size
                self._reserved += size
                self.max_reserved = max(self.max_reserved, self._reserved)
            finally:
                self._waiters -= 1

    async def release(self, owner: str) -> None:
        async with self._condition:
            size = self._tickets.pop(owner, None)
            if size is None:
                return
            self._reserved -= size
            if self._reserved < 0:
                self._reserved = 0
            self._condition.notify_all()


class ExecutionGuard:
    """Lease and cancel checkpoint. Each check opens its own short Session."""

    def __init__(
        self,
        task_id: str,
        plan_version: int,
        owner_id: str,
        attempt_id: str,
    ) -> None:
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("task_id is required")
        if isinstance(plan_version, bool) or not isinstance(plan_version, int):
            raise ValueError("plan_version must be an int")
        if not isinstance(owner_id, str) or not owner_id:
            raise ValueError("owner_id is required")
        if not isinstance(attempt_id, str) or not attempt_id:
            raise ValueError("attempt_id is required")
        self.task_id = task_id
        self.plan_version = plan_version
        self.owner_id = owner_id
        self.attempt_id = attempt_id
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def checkpoint(self) -> None:
        if self._cancel.is_set():
            raise RepoVectorError("INGEST_EXECUTION_LOST")
        from sqlmodel import Session

        from ..storage.db import get_engine
        from ..storage.repositories import ExecutionLeaseRepository

        with Session(get_engine()) as session:
            lease = ExecutionLeaseRepository(session).get(self.task_id)
        if lease is None or lease.owner_id != self.owner_id:
            raise RepoVectorError("INGEST_EXECUTION_LOST")
        expires_at = lease.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            raise RepoVectorError("INGEST_EXECUTION_LOST")


def _bad_count(value: object, *, minimum: int) -> bool:
    return isinstance(value, bool) or not isinstance(value, int) or value < minimum
