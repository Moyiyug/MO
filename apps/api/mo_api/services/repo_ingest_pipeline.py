"""Bounded repo-ingest scheduler. Workers return results; one owner publishes."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from langgraph.errors import GraphInterrupt

from .repo_index_policy import IndexExpansionApprovalRequired
from .repo_ingest_control import RepoSnapshotHandle, ResidentBudget

CLONE_WORKERS = 1
INDEX_WRITERS = 1


@dataclass
class RepoOutcome:
    input_position: int
    repo_url: str
    card: dict[str, Any] | None = None
    evidence_ids: list[str] = field(default_factory=list)
    safe_error_code: str | None = None
    needs_review: bool = False
    payload: Any = None


@dataclass
class PipelineHooks:
    clone: Callable[[int, str], Awaitable[Any]]
    embed: Callable[[int, str, Any], Awaitable[Any]]
    write: Callable[[int, str, Any], Awaitable[Any]]
    card: Callable[[int, str, Any], Awaitable[RepoOutcome]]


class _StageSkipped(Exception):
    """The stage semaphore was acquired after the pipeline had stopped."""


def _admission_stop(exc: BaseException) -> bool:
    if isinstance(exc, IndexExpansionApprovalRequired):
        return True
    return bool(getattr(exc, "needs_review", False))


class RepoIngestPipeline:
    """Overlap acquire with a previous index write. One acquire, one index, one card lane."""

    def __init__(
        self,
        hooks: PipelineHooks,
        *,
        max_inflight: int = 1,
        max_buffer_bytes: int = 67_108_864,
        card_concurrency: int = 1,
    ) -> None:
        if max_inflight < 1 or max_inflight > 3:
            raise ValueError("max_inflight must be 1..3")
        if card_concurrency < 1 or card_concurrency > 3:
            raise ValueError("card_concurrency must be 1..3")
        if max_buffer_bytes < 1_048_576:
            raise ValueError("max_buffer_bytes below 1MiB")
        self.hooks = hooks
        self.max_inflight = max_inflight
        self.max_buffer_bytes = max_buffer_bytes
        self.card_concurrency = card_concurrency
        # acquire/index/card are the real work. The digest hook is not an embed lane.
        self.active = {"acquire": 0, "index": 0, "card": 0, "inflight": 0}
        self.waiting = {"acquire": 0, "index": 0, "card": 0, "inflight": 0}
        self.max_seen = {"acquire": 0, "index": 0, "card": 0, "inflight": 0}
        self.budget = ResidentBudget(max_buffer_bytes)
        self._stopped = False

    @property
    def max_reserved(self) -> int:
        return self.budget.max_reserved

    def stop(self) -> None:
        self._stopped = True

    async def run(self, repo_urls: list[str]) -> list[RepoOutcome]:
        inflight = asyncio.Semaphore(self.max_inflight)
        clone = asyncio.Semaphore(CLONE_WORKERS)
        write = asyncio.Semaphore(INDEX_WRITERS)
        card = asyncio.Semaphore(self.card_concurrency)

        def _stopped_outcome(position: int, repo_url: str) -> RepoOutcome:
            return RepoOutcome(
                position, repo_url, safe_error_code="PIPELINE_STOPPED", needs_review=False
            )

        async def _one(position: int, repo_url: str) -> RepoOutcome:
            outcome = RepoOutcome(position, repo_url)
            owner = f"{position}:{repo_url}"
            held_ticket = False
            async with inflight:
                await self._enter("inflight")
                try:
                    if self._stopped:
                        return _stopped_outcome(position, repo_url)
                    async with self._hold(clone, "acquire"):
                        if self._stopped:
                            raise _StageSkipped()
                        cloned = await self.hooks.clone(position, repo_url)
                    if self._stopped:
                        raise _StageSkipped()
                    if not isinstance(cloned, RepoSnapshotHandle):
                        raise TypeError("clone hook must return RepoSnapshotHandle")
                    await self.budget.reserve(owner, cloned.utf8_bytes)
                    held_ticket = True
                    if self._stopped:
                        raise _StageSkipped()
                    embedded = await self.hooks.embed(position, repo_url, cloned)
                    async with self._hold(write, "index"):
                        if self._stopped:
                            raise _StageSkipped()
                        written = await self.hooks.write(position, repo_url, embedded)
                    async with self._hold(card, "card"):
                        if self._stopped:
                            raise _StageSkipped()
                        produced = await self.hooks.card(position, repo_url, written)
                        if produced.needs_review:
                            self._stopped = True
                    outcome.card = produced.card
                    outcome.evidence_ids = list(produced.evidence_ids)
                    outcome.safe_error_code = produced.safe_error_code
                    outcome.needs_review = produced.needs_review
                    outcome.payload = produced.payload
                except _StageSkipped:
                    return _stopped_outcome(position, repo_url)
                except GraphInterrupt:
                    raise
                except IndexExpansionApprovalRequired:
                    self._stopped = True
                    raise
                except Exception as exc:
                    from ..adapters.repo_ingest.worker_contract import public_error_code

                    outcome.safe_error_code = public_error_code(exc)
                    outcome.needs_review = bool(getattr(exc, "needs_review", False))
                    if outcome.needs_review:
                        self._stopped = True
                finally:
                    if held_ticket:
                        await self.budget.release(owner)
                        held_ticket = False
                    await self._leave("inflight")
            return outcome

        tasks = [
            asyncio.create_task(_one(index, url))
            for index, url in enumerate(repo_urls)
        ]
        # An expansion/approval stop in one repo must not cancel a sibling mid-clone: the
        # others see _stopped at their next checkpoint and return PIPELINE_STOPPED, so the
        # resumed run re-ingests them cleanly. Other errors still cancel everything.
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for item in results:
            if isinstance(item, BaseException) and not isinstance(item, IndexExpansionApprovalRequired):
                raise item
        for item in results:
            if isinstance(item, BaseException):
                raise item
        return sorted(results, key=lambda item: item.input_position)

    def _hold(self, sem: asyncio.Semaphore, name: str):
        pipeline = self

        class _Hold:
            def __init__(self) -> None:
                self.entered = False

            async def __aenter__(self) -> _Hold:
                pipeline.waiting[name] += 1
                try:
                    await sem.acquire()
                finally:
                    pipeline.waiting[name] -= 1
                try:
                    pipeline.active[name] += 1
                    pipeline.max_seen[name] = max(
                        pipeline.max_seen[name], pipeline.active[name]
                    )
                    self.entered = True
                    return self
                except BaseException:
                    sem.release()
                    raise

            async def __aexit__(self, exc_type, exc, tb) -> bool:
                if exc is not None and _admission_stop(exc):
                    pipeline._stopped = True
                if self.entered:
                    pipeline.active[name] -= 1
                    self.entered = False
                sem.release()
                return False

        return _Hold()

    async def _enter(self, name: str) -> None:
        self.active[name] += 1
        self.max_seen[name] = max(self.max_seen[name], self.active[name])

    async def _leave(self, name: str) -> None:
        self.active[name] -= 1
