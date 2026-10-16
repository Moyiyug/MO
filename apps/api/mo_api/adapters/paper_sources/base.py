"""Pluggable paper-source interface. Concrete sources arrive in later tasks."""

from __future__ import annotations

from abc import ABC, abstractmethod

from mo_api.models.paper import PaperIds, PaperRecord


class SourceUnavailable(Exception):
    """Connect, timeout, or a 5xx response that is not retried."""


class SourceRateLimited(SourceUnavailable):
    """429 or 503 that is still failing after one Retry-After retry."""


class SourceBudgetExceeded(Exception):
    """The task-wide HTTP request budget is exhausted."""


class PaperSource(ABC):
    name: str

    def __init__(self, http: SourceHttp):
        self.http = http
        self.settings = None

    @abstractmethod
    async def probe(self) -> bool:
        """One cheap request. True means the source is usable."""

    async def get_by_ids(self, ids: PaperIds) -> PaperRecord | None:
        return None

    async def search(self, query: str, limit: int = 10) -> list[PaperRecord]:
        return []

    async def references(self, ids: PaperIds, limit: int = 50) -> list[PaperRecord]:
        return []

    async def citations(self, ids: PaperIds, limit: int = 50) -> list[PaperRecord]:
        return []

    async def fulltext(self, record: PaperRecord) -> tuple[str, str] | None:
        return None
