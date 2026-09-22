"""Bounded repo-ingest scheduler. Workers return results; one owner publishes."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from langgraph.errors import GraphInterrupt

from .repo_index_policy import IndexExpansionApprovalRequired

CLONE_WORKERS = 1
EMBED_WORKERS = 1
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
    byte_size: Callable[[Any], int] = lambda _payload: 1
    estimate: Callable[[str], int] = lambda _url: 1


class RepoIngestPipeline:
    """Overlap clone with a previous embed. Never run two embeds, writes, or clones."""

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
        self.active = {"clone": 0, "embed": 0, "write": 0, "card": 0, "inflight": 0}
        self.waiting = {"clone": 0, "embed": 0, "write": 0, "card": 0, "inflight": 0}
        self.max_seen = {"clone": 0, "embed": 0, "write": 0, "card": 0, "inflight": 0}
        self._reserved = 0
        self.max_reserved = 0
        self._budget = asyncio.Condition()
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True

    async def run(self, repo_urls: list[str]) -> list[RepoOutcome]:
        inflight = asyncio.Semaphore(self.max_inflight)
        clone = asyncio.Semaphore(CLONE_WORKERS)
        embed = asyncio.Semaphore(EMBED_WORKERS)
        write = asyncio.Semaphore(INDEX_WRITERS)
        card = asyncio.Semaphore(self.card_concurrency)

        async def _stopped_outcome(position: int, repo_url: str) -> RepoOutcome:
            return RepoOutcome(
                position, repo_url, safe_error_code="PIPELINE_STOPPED", needs_review=False
            )

        async def _one(position: int, repo_url: str) -> RepoOutcome:
            outcome = RepoOutcome(position, repo_url)
            async with inflight:
                await self._enter("inflight")
                if self._stopped:
                    await self._leave("inflight")
                    return await _stopped_outcome(position, repo_url)
                reserved = 0
                try:
                    estimate = max(1, int(self.hooks.estimate(repo_url)))
                    await self._reserve(estimate)
                    reserved = estimate
                    async with self._hold(clone, "clone"):
                        cloned = await self.hooks.clone(position, repo_url)
                    actual = max(1, int(self.hooks.byte_size(cloned)))
                    if actual > reserved:
                        await self._reserve(actual - reserved)
                        reserved = actual
                    async with self._hold(embed, "embed"):
                        embedded = await self.hooks.embed(position, repo_url, cloned)
                    async with self._hold(write, "write"):
                        written = await self.hooks.write(position, repo_url, embedded)
                    async with self._hold(card, "card"):
                        produced = await self.hooks.card(position, repo_url, written)
                    outcome.card = produced.card
                    outcome.evidence_ids = list(produced.evidence_ids)
                    outcome.safe_error_code = produced.safe_error_code
                    outcome.needs_review = produced.needs_review
                    outcome.payload = produced.payload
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
                    if reserved:
                        await self._release(reserved)
                    await self._leave("inflight")
            return outcome

        tasks = [
            asyncio.create_task(_one(index, url))
            for index, url in enumerate(repo_urls)
        ]
        try:
            done = await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        return sorted(done, key=lambda item: item.input_position)

    async def _reserve(self, size: int) -> None:
        async with self._budget:
            while self._reserved and (
                size > self.max_buffer_bytes or self._reserved + size > self.max_buffer_bytes
            ):
                await self._budget.wait()
            self._reserved += size
            self.max_reserved = max(self.max_reserved, self._reserved)

    async def _release(self, size: int) -> None:
        async with self._budget:
            self._reserved = max(0, self._reserved - size)
            self._budget.notify_all()

    def _hold(self, sem: asyncio.Semaphore, name: str):
        pipeline = self

        class _Hold:
            async def __aenter__(self):
                pipeline.waiting[name] += 1
                await sem.acquire()
                pipeline.waiting[name] -= 1
                await pipeline._enter(name)
                return self

            async def __aexit__(self, exc_type, exc, tb):
                await pipeline._leave(name)
                sem.release()
                return False

        return _Hold()

    async def _enter(self, name: str) -> None:
        self.active[name] += 1
        self.max_seen[name] = max(self.max_seen[name], self.active[name])

    async def _leave(self, name: str) -> None:
        self.active[name] -= 1
