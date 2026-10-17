"""Ingest failures are classified once. A second fetch is not the default."""

from __future__ import annotations

import logging
import re
import time
from types import SimpleNamespace

import pytest
from sqlmodel import Session

from mo_api.adapters.repo_ingest.gitingest_adapter import GitingestAdapter, RepoIngestError
from mo_api.services.event_bus import EventBus
from mo_api.services.evidence_service import EvidenceService
from mo_api.storage.repositories import ExecutionLeaseRepository
from mo_api.storage.tables import TaskTable
from mo_api.workflows.execute_context import ExecuteContext, clear_context, register_context
from mo_api.workflows.nodes.repo_ingest import repo_ingest
from mo_api.workflows.state import MOState

_URL = "https://github.com/o/r"
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


def _adapter_settings():
    return SimpleNamespace(
        repo_ingest_max_bytes=50_000_000,
        repo_ingest_exclude_patterns=".git",
        repo_ingest_include_patterns="*.py",
    )


def _note(calls: list[list[str]], patterns) -> None:
    if not patterns:
        calls.append([])
        return
    calls.append(sorted(str(item) for item in patterns))


def _install_fake_run_ingest(monkeypatch, handler):
    """Count `_run_ingest` calls. The current nested helper is reached via ingest_async."""
    calls: list[list[str]] = []

    async def fake_run_ingest(self, repo_url, include_patterns, token=None):
        del self, token
        _note(calls, include_patterns)
        return await handler(repo_url, include_patterns)

    async def fake_ingest_async(repo_url, **kwargs):
        patterns = kwargs.get("include_patterns")
        _note(calls, patterns)
        return await handler(repo_url, patterns)

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.get_settings",
        _adapter_settings,
    )
    monkeypatch.setattr(
        GitingestAdapter,
        "_run_ingest",
        fake_run_ingest,
        raising=False,
    )
    monkeypatch.setitem(
        __import__("sys").modules,
        "gitingest",
        type("M", (), {"ingest_async": staticmethod(fake_ingest_async)})(),
    )

    def _no_network(*args, **kwargs):
        del args, kwargs
        raise AssertionError("ingest failure path must not open a network fallback")

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.urlopen",
        _no_network,
    )
    return calls


def _assert_failure(exc: BaseException, code: str, attempts: int) -> None:
    assert isinstance(exc, RepoIngestError)
    assert exc.code == code
    assert str(exc) == code
    assert exc.attempts == attempts
    assert _SAFE_CODE.fullmatch(str(exc))


async def test_timeout_calls_run_ingest_once(monkeypatch, caplog) -> None:
    async def handler(repo_url, patterns):
        del repo_url, patterns
        raise TimeoutError("Operation timed out after 60 seconds")

    calls = _install_fake_run_ingest(monkeypatch, handler)
    adapter = GitingestAdapter()
    with caplog.at_level(logging.WARNING):
        with pytest.raises(RepoIngestError) as caught:
            await adapter.ingest(_URL, deadline=time.monotonic() + 60)

    assert len(calls) == 1
    _assert_failure(caught.value, "INGEST_TIMEOUT", 1)
    assert "timed out" not in str(caught.value).lower()
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "INGEST_TIMEOUT" in logged
    assert "timed out" not in logged.lower()


async def test_connection_reset_retries_once_only_before_deadline(monkeypatch) -> None:
    async def handler(repo_url, patterns):
        del repo_url, patterns
        raise ConnectionResetError("connection reset by peer")

    calls = _install_fake_run_ingest(monkeypatch, handler)
    adapter = GitingestAdapter()
    with pytest.raises(RepoIngestError) as caught:
        await adapter.ingest(_URL, deadline=time.monotonic() + 60)

    assert len(calls) == 2
    assert calls[0] == calls[1] == ["*.py"]
    _assert_failure(caught.value, "INGEST_TRANSIENT", 2)
    assert "connection reset" not in str(caught.value).lower()

    calls.clear()
    with pytest.raises(RepoIngestError) as caught_late:
        await adapter.ingest(_URL, deadline=time.monotonic() - 1)

    assert len(calls) == 1
    _assert_failure(caught_late.value, "INGEST_TRANSIENT", 1)


async def test_size_limit_message_calls_run_ingest_once(monkeypatch) -> None:
    async def handler(repo_url, patterns):
        del repo_url, patterns
        raise RuntimeError("content exceeds max size")

    calls = _install_fake_run_ingest(monkeypatch, handler)
    adapter = GitingestAdapter()
    with pytest.raises(RepoIngestError) as caught:
        await adapter.ingest(_URL, deadline=time.monotonic() + 60)

    assert len(calls) == 1
    _assert_failure(caught.value, "INGEST_CONTENT_LIMIT", 1)
    assert "max size" not in str(caught.value).lower()


async def test_git_failure_and_incomplete_result_drop_the_token(monkeypatch) -> None:
    token = "ghp_thisisnotarealtoken"

    async def handler(repo_url, patterns):
        del repo_url, patterns
        raise RuntimeError(
            f"git exit status 128 for https://{token}@github.com/tensorflow/tensorflow"
            " result file is incomplete"
        )

    calls = _install_fake_run_ingest(monkeypatch, handler)
    adapter = GitingestAdapter()
    with pytest.raises(RepoIngestError) as caught:
        await adapter.ingest(_URL, token=token, deadline=time.monotonic() + 30)

    assert len(calls) == 1
    _assert_failure(caught.value, "INGEST_RESULT_UNKNOWN", 1)
    assert token not in str(caught.value)
    assert "tensorflow" not in str(caught.value)
    assert "incomplete" not in str(caught.value)


async def test_not_found_calls_run_ingest_once(monkeypatch) -> None:
    async def handler(repo_url, patterns):
        del repo_url, patterns
        raise RuntimeError("404 repository does not exist")

    calls = _install_fake_run_ingest(monkeypatch, handler)
    adapter = GitingestAdapter()
    with pytest.raises(RepoIngestError) as caught:
        await adapter.ingest(_URL)

    assert len(calls) == 1
    _assert_failure(caught.value, "INGEST_NOT_FOUND", 1)
    assert "404" not in str(caught.value)
    assert "exist" not in str(caught.value).lower()


async def test_not_found_recheck_reachable_retries_as_transient(
    monkeypatch, caplog
) -> None:
    async def handler(repo_url, patterns):
        raise RuntimeError("404 repository does not exist")

    calls = _install_fake_run_ingest(monkeypatch, handler)

    async def _exists(repo_url):
        del repo_url
        return True

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter._ls_remote_exists",
        _exists,
    )
    caplog.set_level(logging.WARNING)
    with pytest.raises(RepoIngestError) as caught:
        await GitingestAdapter().ingest(_URL, deadline=time.monotonic() + 60)
    assert len(calls) == 2
    # Second failure is attempts == 2, so it is not rechecked and stays NOT_FOUND.
    _assert_failure(caught.value, "INGEST_NOT_FOUND", 2)
    assert _URL not in caplog.text
    assert "repository does not exist" not in caplog.text


async def test_not_found_recheck_missing_keeps_not_found(monkeypatch) -> None:
    async def handler(repo_url, patterns):
        raise RuntimeError("404 repository does not exist")

    calls = _install_fake_run_ingest(monkeypatch, handler)

    async def _exists(repo_url):
        del repo_url
        return False

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter._ls_remote_exists",
        _exists,
    )
    with pytest.raises(RepoIngestError) as caught:
        await GitingestAdapter().ingest(_URL, deadline=time.monotonic() + 60)
    assert len(calls) == 1
    _assert_failure(caught.value, "INGEST_NOT_FOUND", 1)


async def test_not_found_recheck_reachable_after_deadline_is_transient(
    monkeypatch,
) -> None:
    async def handler(repo_url, patterns):
        raise RuntimeError("404 repository does not exist")

    calls = _install_fake_run_ingest(monkeypatch, handler)

    async def _exists(repo_url):
        del repo_url
        return True

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter._ls_remote_exists",
        _exists,
    )
    with pytest.raises(RepoIngestError) as caught:
        await GitingestAdapter().ingest(_URL, deadline=time.monotonic() - 1)
    assert len(calls) == 1
    _assert_failure(caught.value, "INGEST_TRANSIENT", 1)


def _node_settings(tmp_path):
    return SimpleNamespace(
        chroma_index_dir=str(tmp_path / "chroma"),
        repo_ingest_max_inflight=1,
        repo_ingest_max_buffer_bytes=67_108_864,
        repo_card_concurrency=1,
        repo_index_policy="full",
        repo_index_max_chunks_per_repo=5000,
        repo_index_approved_seconds=180,
        repo_index_seconds_per_chunk=0.05,
        repo_ingest_max_bytes=50_000_000,
        repo_ingest_exclude_patterns=".git,.env",
        repo_ingest_include_patterns="*.py",
        repo_ingest_worker_timeout_seconds=180,
    )


def _success_content(repo_url: str) -> dict[str, str]:
    return {
        "README.md": f"# {repo_url}\n",
        "src/main.py": "def main():\n    return 1\n",
    }


async def test_approved_repo_survives_one_clone_failure_by_retry(
    engine, tmp_path, monkeypatch
) -> None:
    from mo_api.storage.repo_chunking import chunk_text, content_hash
    from mo_api.storage.repo_embedding_cache import make_cache_key
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository
    from mo_api.storage.vector_store import TaskVectorStore

    urls = [f"https://github.com/example/repo-{index}" for index in range(1, 3)]
    third = urls[1]
    attempts: dict[str, int] = {}

    async def _missing(repo_url):
        del repo_url
        return False

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter._ls_remote_exists", _missing
    )
    timeout_body = "TIMEOUT_REPO_BODY must not be embedded"

    async def handler(repo_url, patterns):
        del patterns
        attempts[repo_url] = attempts.get(repo_url, 0) + 1
        if repo_url == third and attempts[repo_url] == 1:
            # The hnswlib case: one spurious "not found" while the repo exists.
            raise RuntimeError("404 repository does not exist")
        content = _success_content(repo_url)
        return ("summary", "\n".join(sorted(content)), content)

    _install_fake_run_ingest(monkeypatch, handler)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: _node_settings(tmp_path),
    )
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.onnx_minilm_cache_present",
        lambda: True,
    )

    recorded: list[tuple[str, str, str]] = []
    import contextvars

    source_var = contextvars.ContextVar("ingest_cache_source", default="")
    real_embed = TaskVectorStore._embed_compute_group
    real_append = TaskVectorStore._append_cache_event

    def _embed(self, group, *args, **kwargs):
        token = source_var.set(str(kwargs.get("canonical") or ""))
        try:
            return real_embed(self, group, *args, **kwargs)
        finally:
            source_var.reset(token)

    def _append(self, key, status, *, cache_read_ok=False):
        recorded.append((source_var.get(), str(key), str(status)))
        return real_append(self, key, status, cache_read_ok=cache_read_ok)

    monkeypatch.setattr(TaskVectorStore, "_embed_compute_group", _embed)
    monkeypatch.setattr(TaskVectorStore, "_append_cache_event", _append)

    holder: dict[str, TaskVectorStore] = {}

    def _factory(task_id: str) -> TaskVectorStore:
        store = holder.get("store")
        if store is None:
            store = TaskVectorStore(
                task_id,
                persist_dir=str(tmp_path / "chroma"),
                plan_version=1,
            )
            holder["store"] = store
        return store

    class _Gateway:
        allow_legacy_reader_fallback = True

        def resolve_role(self, role):
            del role
            return type("Profile", (), {"id": "fake"})()

        async def complete_recipe(self, recipe_id, messages, **kwargs):
            del recipe_id, messages, kwargs
            return '{"project_type":"library","entrypoints":["src/main.py"],"risks":[]}'

        async def complete(self, profile, messages, **kwargs):
            return await self.complete_recipe("complete", messages)

    class _Adapter:
        def __init__(self) -> None:
            self._inner = GitingestAdapter()

        async def ingest(self, repo_url: str, *, token: str | None = None):
            return await self._inner._ingest_in_process(repo_url, token=token)

    task_id = "ingest-retry-not-found"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="检查入口与安装方式",
                repo_urls=urls,
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, "owner-1", ttl_seconds=120)

    bus = EventBus()
    register_context(
        task_id,
        ExecuteContext(
            task_id=task_id,
            event_bus=bus,
            evidence_service=EvidenceService(Session(engine)),
            repo_adapter=_Adapter(),
            paper_adapter=None,  # type: ignore[arg-type]
            web_adapter=None,  # type: ignore[arg-type]
            model_gateway=_Gateway(),
            vector_store_factory=_factory,
            sandbox_runner=None,  # type: ignore[arg-type]
            owner_id="owner-1",
            plan_version=1,
        ),
    )
    state: MOState = {
        "task_id": task_id,
        "goal": "检查入口与安装方式",
        "repo_urls": urls,
        "permissions": {"allow_repo_clone": True},
        "repo_cards": [],
        "evidence_items": [],
        "ingested_repos": [],
        "errors": [],
    }
    try:
        result = await repo_ingest(state)
    finally:
        clear_context(task_id)

    card_urls = {card["repo_url"] for card in result["repo_cards"]}
    assert card_urls == set(urls)
    assert attempts[third] == 2
    assert not [item for item in result.get("errors", []) if isinstance(item, dict) and item.get("repo") == third]


async def test_pipeline_expansion_stop_does_not_cancel_sibling_clone():
    import asyncio

    from mo_api.services.repo_index_policy import IndexExpansionApprovalRequired
    from mo_api.services.repo_ingest_control import RepoSnapshotHandle
    from mo_api.services.repo_ingest_pipeline import PipelineHooks, RepoIngestPipeline, RepoOutcome

    finished: list[str] = []
    b_cloning = asyncio.Event()

    async def clone(_position, url):
        if url.endswith("/b"):
            b_cloning.set()
            await asyncio.sleep(0.05)  # still cloning when /a raises
            finished.append(url)
        return RepoSnapshotHandle(snapshot_ref="0" * 64, utf8_bytes=1, file_count=1)

    async def embed(_position, url, payload):
        if url.endswith("/a"):
            await b_cloning.wait()
            raise IndexExpansionApprovalRequired(estimated_chunks=10)
        return payload

    async def passthrough(_position, url, payload):
        return payload

    async def card(_position, url, payload):
        return RepoOutcome(0, url, card={"repo_url": url})

    pipeline = RepoIngestPipeline(PipelineHooks(clone=clone, embed=embed, write=passthrough, card=card), max_inflight=2)
    with pytest.raises(IndexExpansionApprovalRequired):
        await pipeline.run(["https://x/a", "https://x/b"])
    assert finished == ["https://x/b"]

async def test_five_repo_pipeline_keeps_cards_when_one_times_out(
    engine, tmp_path, monkeypatch
) -> None:
    from mo_api.storage.repo_chunking import chunk_text, content_hash
    from mo_api.storage.repo_embedding_cache import make_cache_key
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository
    from mo_api.storage.vector_store import TaskVectorStore

    urls = [f"https://github.com/example/repo-{index}" for index in range(1, 6)]
    third = urls[2]
    timeout_body = "TIMEOUT_REPO_BODY must not be embedded"

    async def handler(repo_url, patterns):
        del patterns
        if repo_url == third:
            raise TimeoutError("Operation timed out after 60 seconds")
        content = _success_content(repo_url)
        return ("summary", "\n".join(sorted(content)), content)

    _install_fake_run_ingest(monkeypatch, handler)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: _node_settings(tmp_path),
    )
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.onnx_minilm_cache_present",
        lambda: True,
    )

    recorded: list[tuple[str, str, str]] = []
    import contextvars

    source_var = contextvars.ContextVar("ingest_cache_source", default="")
    real_embed = TaskVectorStore._embed_compute_group
    real_append = TaskVectorStore._append_cache_event

    def _embed(self, group, *args, **kwargs):
        token = source_var.set(str(kwargs.get("canonical") or ""))
        try:
            return real_embed(self, group, *args, **kwargs)
        finally:
            source_var.reset(token)

    def _append(self, key, status, *, cache_read_ok=False):
        recorded.append((source_var.get(), str(key), str(status)))
        return real_append(self, key, status, cache_read_ok=cache_read_ok)

    monkeypatch.setattr(TaskVectorStore, "_embed_compute_group", _embed)
    monkeypatch.setattr(TaskVectorStore, "_append_cache_event", _append)

    holder: dict[str, TaskVectorStore] = {}

    def _factory(task_id: str) -> TaskVectorStore:
        store = holder.get("store")
        if store is None:
            store = TaskVectorStore(
                task_id,
                persist_dir=str(tmp_path / "chroma"),
                plan_version=1,
            )
            holder["store"] = store
        return store

    class _Gateway:
        allow_legacy_reader_fallback = True

        def resolve_role(self, role):
            del role
            return type("Profile", (), {"id": "fake"})()

        async def complete_recipe(self, recipe_id, messages, **kwargs):
            del recipe_id, messages, kwargs
            return '{"project_type":"library","entrypoints":["src/main.py"],"risks":[]}'

        async def complete(self, profile, messages, **kwargs):
            return await self.complete_recipe("complete", messages)

    class _Adapter:
        def __init__(self) -> None:
            self._inner = GitingestAdapter()

        async def ingest(self, repo_url: str, *, token: str | None = None):
            return await self._inner._ingest_in_process(repo_url, token=token)

    task_id = "ingest-five-timeout"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="检查入口与安装方式",
                repo_urls=urls,
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, "owner-1", ttl_seconds=120)

    bus = EventBus()
    register_context(
        task_id,
        ExecuteContext(
            task_id=task_id,
            event_bus=bus,
            evidence_service=EvidenceService(Session(engine)),
            repo_adapter=_Adapter(),
            paper_adapter=None,  # type: ignore[arg-type]
            web_adapter=None,  # type: ignore[arg-type]
            model_gateway=_Gateway(),
            vector_store_factory=_factory,
            sandbox_runner=None,  # type: ignore[arg-type]
            owner_id="owner-1",
            plan_version=1,
        ),
    )
    state: MOState = {
        "task_id": task_id,
        "goal": "检查入口与安装方式",
        "repo_urls": urls,
        "permissions": {"allow_repo_clone": True},
        "repo_cards": [],
        "evidence_items": [],
        "ingested_repos": [],
        "errors": [],
    }
    try:
        result = await repo_ingest(state)
    finally:
        clear_context(task_id)

    cards = result["repo_cards"]
    card_urls = {card["repo_url"] for card in cards}
    assert len(cards) == 4
    assert card_urls == set(urls) - {third}
    assert all(card.get("evidence_ids") for card in cards)
    evidence = result["evidence_items"]
    evidence_ids = {item["id"] for item in evidence}
    for card in cards:
        assert set(card["evidence_ids"]) <= evidence_ids
    assert third not in {item["source_uri"] for item in evidence}
    outcomes = [
        item.get("msg")
        for item in result["errors"]
        if isinstance(item, dict) and item.get("repo") == third
    ]
    assert outcomes == ["INGEST_TIMEOUT"]
    published = [
        record
        for record in RepoIngestRepository(engine).list_by_task(task_id)
        if record.card_id and record.published_collection
    ]
    assert len(published) == 4
    assert all(record.canonical_source_uri != third for record in published)
    assert all(record.source_uri != third for record in published)

    third_events = [item for item in recorded if item[0] == third]
    assert third_events == []
    assert any(item[0] in card_urls for item in recorded)
    store = holder["store"]
    parts = store._embedder().fingerprint_parts
    success_doc = chunk_text(_success_content(urls[0])["README.md"])[0]
    timeout_doc = chunk_text(timeout_body)[0]
    success_key = make_cache_key(
        content_hash=content_hash(success_doc),
        model_weights_hash=parts.model_weights_hash,
        tokenizer_hash=parts.tokenizer_hash,
        preprocess_version=parts.preprocess_version,
        dimension=parts.dimension,
        normalization=parts.normalization,
    )
    timeout_key = make_cache_key(
        content_hash=content_hash(timeout_doc),
        model_weights_hash=parts.model_weights_hash,
        tokenizer_hash=parts.tokenizer_hash,
        preprocess_version=parts.preprocess_version,
        dimension=parts.dimension,
        normalization=parts.normalization,
    )
    found = store._cache_for(parts.dimension).get_many([success_key, timeout_key])
    assert success_key in found
    assert timeout_key not in found
    assert timeout_key not in {item[1] for item in recorded}

    events = bus.list_since(task_id, 0)
    public = " ".join(
        " ".join(
            [
                event.error_message or "",
                event.input_summary or "",
                event.output_summary or "",
                " ".join(event.logs),
            ]
        )
        for event in events
    )
    assert "timed out" not in public.lower()
    assert "TIMEOUT_REPO_BODY" not in public


async def test_missing_embedding_cache_after_approval_fails_node_instead_of_completing(
    engine, tmp_path, monkeypatch
) -> None:
    """Root cause of the 14:18 run: approval granted but cache still absent returned
    {"errors": ...}; the executor then published repo_ingest as COMPLETED and the
    pipeline ran on with zero repos. It must raise so the task fails."""
    task_id = "ingest-cache-missing"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="g",
                repo_urls=[_URL],
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, "owner-1", ttl_seconds=120)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.onnx_minilm_cache_present", lambda: False
    )
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.interrupt",
        lambda payload: {"approved": True},
    )
    register_context(
        task_id,
        ExecuteContext(
            task_id=task_id,
            event_bus=EventBus(),
            evidence_service=EvidenceService(Session(engine)),
            repo_adapter=None,  # type: ignore[arg-type]
            paper_adapter=None,  # type: ignore[arg-type]
            web_adapter=None,  # type: ignore[arg-type]
            model_gateway=None,  # type: ignore[arg-type]
            vector_store_factory=lambda tid: None,
            sandbox_runner=None,  # type: ignore[arg-type]
            owner_id="owner-1",
            plan_version=1,
        ),
    )
    state: MOState = {
        "task_id": task_id,
        "goal": "g",
        "repo_urls": [_URL],
        "permissions": {"allow_repo_clone": True},
        "repo_cards": [],
        "evidence_items": [],
        "ingested_repos": [],
        "errors": [],
    }
    try:
        with pytest.raises(RuntimeError):
            await repo_ingest(state)
    finally:
        clear_context(task_id)
