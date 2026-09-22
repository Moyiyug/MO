"""Owner tickets, stop recheck, and execution admission (R02/R03/R04)."""

from __future__ import annotations

import asyncio
import hashlib

import pytest

from mo_api.models.repo_ingest import RepoIngestNeedsReview
from mo_api.services.repo_ingest_control import (
    RepoSnapshotHandle,
    ResidentBudget,
)
from mo_api.services.repo_ingest_pipeline import (
    PipelineHooks,
    RepoIngestPipeline,
    RepoOutcome,
)

_BUDGET = 1_048_576


def _ref(name: str) -> str:
    return hashlib.sha256(name.encode("utf-8")).hexdigest()


def _handle(name: str, size: int) -> RepoSnapshotHandle:
    return RepoSnapshotHandle(snapshot_ref=_ref(name), utf8_bytes=size, file_count=1)


def _urls() -> tuple[str, str]:
    return "https://github.com/o/a", "https://github.com/o/b"


def _pipeline(hooks: PipelineHooks, **kwargs: object) -> RepoIngestPipeline:
    values = {
        "max_inflight": 2,
        "max_buffer_bytes": _BUDGET,
        "card_concurrency": 1,
    }
    values.update(kwargs)
    return RepoIngestPipeline(hooks, **values)  # type: ignore[arg-type]


def _passing_card(position: int, url: str, _payload: object) -> RepoOutcome:
    return RepoOutcome(position, url, card={"repo_url": url})


@pytest.mark.asyncio
async def test_real_size_reservation_does_not_deadlock() -> None:
    url_a, url_b = _urls()
    loads: list[tuple[str, int, int]] = []
    a_in_card = asyncio.Event()
    release_a = asyncio.Event()

    async def clone(_position: int, url: str) -> RepoSnapshotHandle:
        size = 2_000_000 if url == url_a else 100
        return _handle(url, size)

    async def embed(_position: int, url: str, payload: object) -> object:
        loads.append((url, pipeline.budget.ticket_count, pipeline.budget.reserved))
        return payload

    async def write(_position: int, _url: str, payload: object) -> object:
        return payload

    async def card(position: int, url: str, payload: object) -> RepoOutcome:
        if url == url_a:
            a_in_card.set()
            await release_a.wait()
        return _passing_card(position, url, payload)

    pipeline = _pipeline(
        PipelineHooks(clone=clone, embed=embed, write=write, card=card)
    )

    async def _run() -> list[RepoOutcome]:
        task = asyncio.create_task(pipeline.run([url_a, url_b]))
        await a_in_card.wait()
        for _ in range(100):
            if pipeline.budget.waiters >= 1:
                break
            await asyncio.sleep(0)
        assert pipeline.budget.waiters >= 1
        assert [item[0] for item in loads] == [url_a]
        assert loads[0][1:] == (1, 2_000_000)
        release_a.set()
        return await task

    outcomes = await asyncio.wait_for(_run(), 1)
    assert [item.repo_url for item in outcomes] == [url_a, url_b]
    assert [item[0] for item in loads] == [url_a, url_b]
    assert loads[1][1:] == (1, 100)
    assert pipeline.budget.ticket_count == 0
    assert pipeline.budget.reserved == 0
    assert pipeline.max_reserved >= 2_000_000
    assert pipeline.max_reserved != 1

    lone_seen: list[int] = []

    async def lone_embed(_position: int, _url: str, payload: object) -> object:
        lone_seen.append(lone.budget.reserved)
        return payload

    lone = _pipeline(
        PipelineHooks(
            clone=lambda _position, url: _return_handle(url, 2_000_000),
            embed=lone_embed,
            write=write,
            card=lambda position, url, payload: _async_card(position, url),
        ),
        max_inflight=1,
    )
    lone_outcomes = await asyncio.wait_for(
        lone.run(["https://github.com/o/only"]), 1
    )
    assert lone_seen == [2_000_000]
    assert lone_outcomes[0].card is not None
    assert lone.budget.ticket_count == 0
    assert lone.budget.reserved == 0
    assert lone.max_reserved == 2_000_000


async def _return_handle(url: str, size: int) -> RepoSnapshotHandle:
    return _handle(url, size)


async def _async_card(position: int, url: str) -> RepoOutcome:
    return RepoOutcome(position, url, card={"repo_url": url})


@pytest.mark.asyncio
async def test_two_over_budget_loads_are_exclusive() -> None:
    url_a, url_b = _urls()
    loads: list[tuple[str, int, int]] = []
    a_in_card = asyncio.Event()
    release_a = asyncio.Event()
    current = {"n": 0, "peak": 0}

    async def clone(_position: int, url: str) -> RepoSnapshotHandle:
        return _handle(url, 2_000_000)

    async def embed(_position: int, url: str, payload: object) -> object:
        current["n"] += 1
        current["peak"] = max(current["peak"], current["n"])
        loads.append((url, pipeline.budget.ticket_count, pipeline.budget.reserved))
        await asyncio.sleep(0)
        current["n"] -= 1
        return payload

    async def write(_position: int, _url: str, payload: object) -> object:
        return payload

    async def card(position: int, url: str, payload: object) -> RepoOutcome:
        if url == url_a:
            a_in_card.set()
            await release_a.wait()
        return _passing_card(position, url, payload)

    pipeline = _pipeline(
        PipelineHooks(clone=clone, embed=embed, write=write, card=card),
        card_concurrency=2,
    )

    async def _run() -> list[RepoOutcome]:
        task = asyncio.create_task(pipeline.run([url_a, url_b]))
        await a_in_card.wait()
        for _ in range(100):
            if pipeline.budget.waiters >= 1:
                break
            await asyncio.sleep(0)
        assert pipeline.budget.waiters >= 1
        assert [item[0] for item in loads] == [url_a]
        release_a.set()
        return await task

    outcomes = await asyncio.wait_for(_run(), 1)
    assert [item.card for item in outcomes] == [
        {"repo_url": url_a},
        {"repo_url": url_b},
    ]
    assert [item[0] for item in loads] == [url_a, url_b]
    assert loads[1][1:] == (1, 2_000_000)
    assert current["peak"] == 1
    assert pipeline.max_reserved == 2_000_000
    assert pipeline.budget.ticket_count == 0
    assert pipeline.budget.reserved == 0


@pytest.mark.asyncio
async def test_cancelled_waiter_does_not_keep_a_ticket() -> None:
    budget = ResidentBudget(_BUDGET)
    await budget.reserve("holder", _BUDGET)
    with pytest.raises(ValueError):
        await budget.reserve("holder", 10)

    waiter = asyncio.create_task(budget.reserve("waiter", _BUDGET))
    for _ in range(50):
        if budget.waiters >= 1:
            break
        await asyncio.sleep(0)
    assert budget.waiters == 1
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert budget.ticket_count == 1
    assert budget.reserved == _BUDGET
    await budget.release("holder")
    await budget.release("missing")
    assert budget.reserved == 0
    assert budget.ticket_count == 0


@pytest.mark.asyncio
async def test_needs_review_does_not_start_queued_card() -> None:
    url_a, url_b = _urls()
    card_calls: list[str] = []

    async def clone(_position: int, url: str) -> RepoSnapshotHandle:
        return _handle(url, 100)

    async def embed(_position: int, _url: str, payload: object) -> object:
        return payload

    async def write(_position: int, _url: str, payload: object) -> object:
        return payload

    async def card(position: int, url: str, _payload: object) -> RepoOutcome:
        if url == url_a:
            card_calls.append("a")
            for _ in range(50):
                if pipeline.waiting["card"] >= 1:
                    break
                await asyncio.sleep(0)
            assert pipeline.waiting["card"] == 1
            raise RepoIngestNeedsReview("CARD_RESULT_UNKNOWN", url)
        card_calls.append("b")
        return RepoOutcome(position, url, card={"repo_url": url})

    pipeline = _pipeline(
        PipelineHooks(clone=clone, embed=embed, write=write, card=card),
        max_inflight=2,
        card_concurrency=1,
    )
    outcomes = await asyncio.wait_for(pipeline.run([url_a, url_b]), 1)
    assert card_calls == ["a"]
    assert outcomes[0].needs_review is True
    assert outcomes[0].safe_error_code == "CARD_RESULT_UNKNOWN"
    assert outcomes[1].safe_error_code == "PIPELINE_STOPPED"
    assert outcomes[1].needs_review is False
    assert pipeline.budget.ticket_count == 0
    assert pipeline.budget.reserved == 0


@pytest.mark.asyncio
async def test_inflight_clone_finishes_without_starting_card() -> None:
    url_a, url_b = _urls()
    card_calls: list[str] = []
    clone_finished: list[str] = []
    b_inside = asyncio.Event()
    a_done = asyncio.Event()

    async def clone(_position: int, url: str) -> RepoSnapshotHandle:
        if url == url_b:
            b_inside.set()
            await a_done.wait()
            clone_finished.append(url)
        return _handle(url, 100)

    async def embed(_position: int, _url: str, payload: object) -> object:
        return payload

    async def write(_position: int, _url: str, payload: object) -> object:
        return payload

    async def card(position: int, url: str, _payload: object) -> RepoOutcome:
        card_calls.append(url)
        if url == url_a:
            await b_inside.wait()
            a_done.set()
            raise RepoIngestNeedsReview("CARD_RESULT_UNKNOWN", url)
        return RepoOutcome(position, url, card={"repo_url": url})

    pipeline = _pipeline(
        PipelineHooks(clone=clone, embed=embed, write=write, card=card),
        max_inflight=2,
        card_concurrency=1,
    )
    outcomes = await asyncio.wait_for(pipeline.run([url_a, url_b]), 1)
    assert clone_finished == [url_b]
    assert card_calls == [url_a]
    assert outcomes[0].needs_review is True
    assert outcomes[0].safe_error_code == "CARD_RESULT_UNKNOWN"
    assert outcomes[1].safe_error_code == "PIPELINE_STOPPED"
    assert outcomes[1].needs_review is False
    assert pipeline.budget.ticket_count == 0


@pytest.mark.asyncio
async def test_started_card_is_kept_when_sibling_needs_review() -> None:
    url_a, url_b = _urls()
    card_calls: list[str] = []
    b_inside = asyncio.Event()
    let_b_finish = asyncio.Event()

    async def clone(_position: int, url: str) -> RepoSnapshotHandle:
        return _handle(url, 100)

    async def embed(_position: int, _url: str, payload: object) -> object:
        return payload

    async def write(_position: int, _url: str, payload: object) -> object:
        return payload

    async def card(position: int, url: str, _payload: object) -> RepoOutcome:
        card_calls.append("b" if url == url_b else "a")
        if url == url_b:
            b_inside.set()
            await let_b_finish.wait()
            return RepoOutcome(position, url, card={"repo_url": url}, payload={"kept": True})
        await b_inside.wait()
        let_b_finish.set()
        raise RepoIngestNeedsReview("CARD_RESULT_UNKNOWN", url)

    pipeline = _pipeline(
        PipelineHooks(clone=clone, embed=embed, write=write, card=card),
        max_inflight=2,
        card_concurrency=2,
    )
    outcomes = await asyncio.wait_for(pipeline.run([url_a, url_b]), 1)
    assert card_calls == ["a", "b"]
    assert outcomes[0].needs_review is True
    assert outcomes[0].safe_error_code == "CARD_RESULT_UNKNOWN"
    assert outcomes[1].card == {"repo_url": url_b}
    assert outcomes[1].payload == {"kept": True}
    assert outcomes[1].needs_review is False
    assert pipeline.budget.ticket_count == 0
    assert pipeline.budget.reserved == 0
