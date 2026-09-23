"""Bounded pipeline scheduling. Barriers, not wall-clock sleeps, prove the caps."""

from __future__ import annotations

import asyncio
import hashlib

import pytest

from mo_api.services.repo_ingest_control import RepoSnapshotHandle
from mo_api.services.repo_ingest_pipeline import PipelineHooks, RepoIngestPipeline, RepoOutcome


def _handle_for(url: str, size: int = 1) -> RepoSnapshotHandle:
    return RepoSnapshotHandle(
        snapshot_ref=hashlib.sha256(url.encode("utf-8")).hexdigest(),
        utf8_bytes=size,
        file_count=1,
    )


def _hooks(**overrides):
    async def clone(_position: int, url: str):
        return _handle_for(url)

    async def embed(_position: int, url: str, payload):
        return payload

    async def write(_position: int, url: str, payload):
        return payload

    async def card(_position: int, url: str, payload):
        return RepoOutcome(0, url, card={"repo_url": url})

    base = dict(clone=clone, embed=embed, write=write, card=card)
    base.update(overrides)
    return PipelineHooks(**base)


@pytest.mark.asyncio
async def test_channels_overlap_without_breaking_single_lanes():
    a_indexing = asyncio.Event()
    release_index = asyncio.Event()
    saw_acquire_during_index = {"ok": False}

    async def clone(_position: int, url: str):
        if url.endswith("/b"):
            await a_indexing.wait()
            saw_acquire_during_index["ok"] = pipeline.active["index"] == 1
        return _handle_for(url)

    async def write(_position: int, url: str, payload):
        if url.endswith("/a"):
            a_indexing.set()
            for _ in range(40):
                if pipeline.waiting["index"] >= 1:
                    break
                await asyncio.sleep(0)
            assert pipeline.waiting["index"] >= 1
            release_index.set()
        else:
            await release_index.wait()
        return payload

    pipeline = RepoIngestPipeline(
        _hooks(clone=clone, write=write),
        max_inflight=2,
        max_buffer_bytes=1_048_576,
    )

    async def _run():
        return await pipeline.run(
            ["https://github.com/o/a", "https://github.com/o/b"]
        )

    outcomes = await asyncio.wait_for(_run(), timeout=2)
    assert saw_acquire_during_index["ok"]
    assert [item.repo_url for item in outcomes] == [
        "https://github.com/o/a",
        "https://github.com/o/b",
    ]
    assert pipeline.max_seen["index"] == 1
    assert pipeline.max_seen["acquire"] == 1
    assert pipeline.max_seen["card"] == 1
    assert pipeline.max_seen["inflight"] <= 2
    assert "embed" not in pipeline.max_seen
    assert "write" not in pipeline.max_seen
    assert "clone" not in pipeline.max_seen


@pytest.mark.asyncio
async def test_needs_review_does_not_start_the_next_repo():
    from mo_api.models.repo_ingest import RepoIngestNeedsReview

    cloned: list[str] = []

    async def clone(_position: int, url: str):
        cloned.append(url)
        return _handle_for(url)

    async def card(position: int, url: str, payload):
        if url.endswith("/a"):
            raise RepoIngestNeedsReview("CARD_RESULT_UNKNOWN", url)
        return RepoOutcome(position, url, card={"repo_url": url})

    pipeline = RepoIngestPipeline(
        _hooks(clone=clone, card=card),
        max_inflight=1,
        max_buffer_bytes=1_048_576,
    )
    outcomes = await pipeline.run(
        ["https://github.com/o/a", "https://github.com/o/b"]
    )
    assert cloned == ["https://github.com/o/a"]
    assert outcomes[0].needs_review is True
    assert outcomes[0].safe_error_code == "CARD_RESULT_UNKNOWN"
    assert outcomes[1].safe_error_code == "PIPELINE_STOPPED"
    assert outcomes[1].needs_review is False


@pytest.mark.asyncio
async def test_oversized_digest_holds_the_buffer_alone():
    async def clone(_position: int, url: str):
        size = 2_000_000 if url.endswith("/big") else 100
        return _handle_for(url, size)

    pipeline = RepoIngestPipeline(
        _hooks(clone=clone),
        max_inflight=2,
        max_buffer_bytes=1_048_576,
    )
    await pipeline.run(["https://github.com/o/big", "https://github.com/o/small"])
    assert pipeline.max_reserved <= 2_000_000
    assert pipeline.max_seen["inflight"] <= 2


@pytest.mark.asyncio
async def test_v2_publish_sets_collection_and_card_together(engine, tmp_path, monkeypatch):
    from sqlmodel import Session

    from mo_api.models.repo import RepoDigest
    from mo_api.storage.repositories import ExecutionLeaseRepository
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository
    from mo_api.storage.tables import TaskTable
    from mo_api.services.repo_index_policy import select_index_content
    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.workflows.nodes.repo_ingest import _build_v2_candidate, _publish_v2_card

    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: type(
            "S",
            (),
            {
                "chroma_index_dir": str(tmp_path),
                "repo_index_policy": "full",
                "repo_index_max_chunks_per_repo": 5000,
            },
        )(),
    )
    task_id = "v2-publish"
    owner = "owner-v2"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="publish",
                repo_urls=["https://github.com/o/r"],
                paper_urls=[],
                output_language="zh",
                permissions={},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, owner, ttl_seconds=120)

    class _Gateway:
        def __init__(self) -> None:
            self.call_count = 0

        def resolve_role(self, role):
            return type("P", (), {"id": "fake-profile"})()

        def profile_id_for_role(self, role):
            return "fake-profile"

        async def complete_recipe(self, recipe_id, messages, **kwargs):
            assert kwargs.get("retry_ambiguous") is False
            self.call_count += 1
            return '{"project_type":"library","entrypoints":["main.py"],"risks":[]}'

    digest = RepoDigest(
        summary="s",
        tree="README.md",
        content={"README.md": "hello", "src/main.py": "print(1)\n"},
        source_uri="https://github.com/o/r",
    )
    store = TaskVectorStore(task_id, persist_dir=str(tmp_path), plan_version=1)
    ctx = type("C", (), {"owner_id": owner, "model_gateway": _Gateway()})()
    ctx.vector_store_factory = lambda _tid: store
    goal = "publish"
    selection = select_index_content(digest, goal, 5000, "full")
    candidate = await _build_v2_candidate(
        task_id,
        1,
        digest.source_uri,
        digest,
        store,
        ctx,
        goal,
        selection,
    )
    card = await _publish_v2_card(task_id, 1, digest.source_uri, digest, candidate, ctx)
    record = RepoIngestRepository(engine).list_by_task(task_id)[0]
    assert record.published_collection == candidate.collection_name
    assert record.card_id == card.id
    assert ctx.model_gateway.call_count == 1
    again = await _publish_v2_card(task_id, 1, digest.source_uri, digest, candidate, ctx)
    assert again.id == card.id
    assert ctx.model_gateway.call_count == 1


def test_defaults_reject_inflight_above_three():
    with pytest.raises(ValueError):
        RepoIngestPipeline(_hooks(), max_inflight=4)
