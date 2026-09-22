"""Bounded pipeline scheduling. Barriers, not wall-clock sleeps, prove the caps."""

from __future__ import annotations

import asyncio

import pytest

from mo_api.services.repo_ingest_pipeline import PipelineHooks, RepoIngestPipeline, RepoOutcome


def _hooks(**overrides):
    async def clone(_position: int, url: str):
        return url

    async def embed(_position: int, url: str, payload):
        return payload

    async def write(_position: int, url: str, payload):
        return payload

    async def card(_position: int, url: str, payload):
        return RepoOutcome(0, url, card={"repo_url": url})

    base = dict(clone=clone, embed=embed, write=write, card=card, byte_size=lambda _payload: 1)
    base.update(overrides)
    return PipelineHooks(**base)


@pytest.mark.asyncio
async def test_channels_overlap_without_breaking_single_lanes():
    a_embedding = asyncio.Event()
    release_embed = asyncio.Event()
    saw_clone_during_embed = {"ok": False}

    async def clone(_position: int, url: str):
        if url.endswith("/b"):
            await a_embedding.wait()
            saw_clone_during_embed["ok"] = True
            release_embed.set()
        return url

    async def embed(_position: int, url: str, payload):
        if url.endswith("/a"):
            a_embedding.set()
            await release_embed.wait()
        return payload

    pipeline = RepoIngestPipeline(
        _hooks(clone=clone, embed=embed),
        max_inflight=2,
        max_buffer_bytes=1_048_576,
    )

    async def _run():
        return await pipeline.run(
            ["https://github.com/o/a", "https://github.com/o/b"]
        )

    outcomes = await asyncio.wait_for(_run(), timeout=2)
    assert saw_clone_during_embed["ok"]
    assert [item.repo_url for item in outcomes] == [
        "https://github.com/o/a",
        "https://github.com/o/b",
    ]
    assert pipeline.max_seen["embed"] == 1
    assert pipeline.max_seen["clone"] == 1
    assert pipeline.max_seen["write"] == 1
    assert pipeline.max_seen["inflight"] <= 2


@pytest.mark.asyncio
async def test_oversized_digest_holds_the_buffer_alone():
    pipeline = RepoIngestPipeline(
        _hooks(
            byte_size=lambda payload: 2_000_000 if str(payload).endswith("/big") else 100
        ),
        max_inflight=2,
        max_buffer_bytes=1_048_576,
    )
    await pipeline.run(["https://github.com/o/big", "https://github.com/o/small"])
    assert pipeline.max_reserved <= 2_000_000
    assert pipeline.max_seen["inflight"] <= 2


def test_defaults_reject_inflight_above_three():
    with pytest.raises(ValueError):
        RepoIngestPipeline(_hooks(), max_inflight=4)
