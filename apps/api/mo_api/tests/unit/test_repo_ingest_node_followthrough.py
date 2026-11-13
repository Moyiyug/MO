"""Shipped repo_ingest path: tiered index, expansion approval, card retry, worker args."""

from __future__ import annotations

from mo_api.tests.step_approval_helpers import approved_resume

import os
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from sqlmodel import Session

from mo_api.models.repo import RepoDigest
from mo_api.services.event_bus import EventBus
from mo_api.services.evidence_service import EvidenceService
from mo_api.storage.repositories import ExecutionLeaseRepository
from mo_api.storage.tables import TaskTable
from mo_api.workflows.execute_context import ExecuteContext, clear_context, register_context
from mo_api.workflows.nodes.repo_ingest import repo_ingest
from mo_api.workflows.state import MOState


def _settings(tmp_path, **overrides):
    values = dict(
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
        repo_ingest_include_patterns="",
        repo_ingest_worker_timeout_seconds=180,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _digest(url: str, content: dict[str, str]) -> RepoDigest:
    return RepoDigest(summary="summary", tree="tree", content=content, source_uri=url)


class _Gateway:
    allow_legacy_reader_fallback = True

    def __init__(self, fail_first: bool = False) -> None:
        self.calls = 0
        self.fail_first = fail_first

    def resolve_role(self, role):
        return type("Profile", (), {"id": "fake"})()

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        self.calls += 1
        if self.fail_first and self.calls == 1:
            from mo_api.adapters.model_gateway.gateway import ModelCallError

            raise ModelCallError("failed")
        return '{"project_type":"library","entrypoints":["src/main.py"],"risks":[]}'

    async def complete(self, profile, messages, **kwargs):
        return await self.complete_recipe("complete", messages)


def _seed(engine, task_id: str, url: str, owner: str) -> None:
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="检查入口与安装方式",
                repo_urls=[url],
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, owner, ttl_seconds=60)


def _context(engine, task_id: str, adapter, gateway, tmp_path, plan_version: int | None):
    from mo_api.storage.vector_store import TaskVectorStore

    return ExecuteContext(
        task_id=task_id,
        event_bus=EventBus(),
        evidence_service=EvidenceService(Session(engine)),
        repo_adapter=adapter,
        paper_adapter=None,  # type: ignore[arg-type]
        web_adapter=None,  # type: ignore[arg-type]
        model_gateway=gateway,
        vector_store_factory=lambda tid: TaskVectorStore(
            tid, persist_dir=str(tmp_path / "chroma"), plan_version=plan_version
        ),
        sandbox_runner=None,  # type: ignore[arg-type]
        owner_id="owner-1",
        plan_version=plan_version,
    )


def _state(task_id: str, url: str | list[str]) -> MOState:
    urls = [url] if isinstance(url, str) else list(url)
    return {
        "task_id": task_id,
        "goal": "检查入口与安装方式",
        "repo_urls": urls,
        "permissions": {"allow_repo_clone": True},
        "repo_cards": [],
        "evidence_items": [],
        "ingested_repos": [],
        "errors": [],
    }


def _graph():
    graph = StateGraph(MOState)
    graph.add_node("repo_ingest", repo_ingest)
    graph.add_edge(START, "repo_ingest")
    graph.add_edge("repo_ingest", END)
    return graph.compile(checkpointer=MemorySaver())


async def _until_interrupt(graph, state, config):
    async for _chunk in graph.astream(state, config, stream_mode="updates"):
        pass
    snapshot = await graph.aget_state(config)
    if snapshot.next != ("repo_ingest",):
        raise AssertionError(
            f"repo_ingest did not stay interrupted, next={snapshot.next!r}"
        )
    return snapshot


def _interrupt_reason(snapshot) -> str:
    for task in snapshot.tasks or ():
        for item in task.interrupts or ():
            value = getattr(item, "value", None)
            if isinstance(value, dict) and isinstance(value.get("reason"), str):
                return value["reason"]
    raise AssertionError("interrupt payload missing")


@pytest.mark.asyncio
async def test_tiered_index_uses_selected_paths_only(engine, tmp_path, monkeypatch):
    from mo_api.services.repo_index_policy import select_index_content
    from mo_api.services.repo_ingest_service import default_input_config
    from mo_api.storage import repo_chunking

    url = "https://github.com/example/tiered"
    content = {
        "README.md": "# demo\n",
        "LICENSE": "MIT\n",
        "pyproject.toml": "[project]\nname='demo'\n",
        "src/main.py": "def main():\n    return 1\n",
    }
    content.update({f"notes/note_{index}.txt": f"note {index}\n" for index in range(12)})
    settings = _settings(
        tmp_path, repo_index_policy="tiered", repo_index_max_chunks_per_repo=8
    )
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings", lambda: settings
    )
    seen: list[set[str]] = []
    real_iter = repo_chunking.iter_chunks

    def _iter(identity, indexed):
        seen.append(set(indexed))
        return real_iter(identity, indexed)

    monkeypatch.setattr(repo_chunking, "iter_chunks", _iter)
    config = default_input_config(settings)
    selection = select_index_content(
        _digest(url, content),
        "检查入口与安装方式",
        int(config["max_chunks"]),
        "tiered",
        approved_seconds=settings.repo_index_approved_seconds,
        seconds_per_chunk=settings.repo_index_seconds_per_chunk,
    )
    assert set(selection.deferred_paths)
    assert set(selection.selected_paths) != set(content)

    class Adapter:
        async def ingest(self, repo_url: str, *, token: str | None = None):
            return _digest(repo_url, content)

    task_id = "tiered-index"
    _seed(engine, task_id, url, "owner-1")
    gateway = _Gateway()
    register_context(
        task_id, _context(engine, task_id, Adapter(), gateway, tmp_path, 1)
    )
    try:
        result = await repo_ingest(_state(task_id, url))
    finally:
        clear_context(task_id)
    assert result["repo_cards"]
    assert seen
    assert seen[0] == set(selection.selected_paths)
    assert seen[0] != set(content)


@pytest.mark.asyncio
async def test_index_expansion_interrupts_until_approved(engine, tmp_path, monkeypatch):
    url = "https://github.com/example/expand"
    content = {
        "README.md": "# demo\n",
        "LICENSE": "MIT\n",
        "src/main.py": "def main():\n    return 1\n",
    }
    settings = _settings(
        tmp_path,
        repo_index_policy="tiered",
        repo_index_max_chunks_per_repo=1,
        repo_index_approved_seconds=1,
        repo_index_seconds_per_chunk=100,
        repo_retrieval_mode="dense",  # these cases price neural embedding
    )
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings", lambda: settings
    )

    class Adapter:
        async def ingest(self, repo_url: str, *, token: str | None = None):
            return _digest(repo_url, content)

    task_id = "expand-index"
    _seed(engine, task_id, url, "owner-1")
    register_context(
        task_id, _context(engine, task_id, Adapter(), _Gateway(), tmp_path, 1)
    )
    graph = _graph()
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        await _until_interrupt(graph, _state(task_id, url), config)
        snapshot = await graph.aget_state(config)
        assert _interrupt_reason(snapshot) == "INDEX_EXPANSION_APPROVAL_REQUIRED"
        await graph.ainvoke(await approved_resume(graph, config), config)
        snapshot = await graph.aget_state(config)
        assert snapshot.next == ()
        assert snapshot.values.get("repo_cards")
    finally:
        clear_context(task_id)


@pytest.mark.asyncio
async def test_approved_card_review_retries_once_and_publishes(engine, tmp_path, monkeypatch):
    from mo_api.services.repo_ingest_service import RepoIngestService

    url = "https://github.com/example/review"
    content = {
        "README.md": "# demo\n",
        "src/main.py": "def main():\n    return 1\n",
    }
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: _settings(tmp_path),
    )
    approved = {"n": 0}
    real_approve = RepoIngestService.approve_card_retry

    def _approve(self):
        approved["n"] += 1
        return real_approve(self)

    monkeypatch.setattr(RepoIngestService, "approve_card_retry", _approve)

    class Adapter:
        async def ingest(self, repo_url: str, *, token: str | None = None):
            return _digest(repo_url, content)

    task_id = "card-review"
    gateway = _Gateway(fail_first=True)
    _seed(engine, task_id, url, "owner-1")
    register_context(
        task_id, _context(engine, task_id, Adapter(), gateway, tmp_path, 1)
    )
    graph = _graph()
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        await _until_interrupt(graph, _state(task_id, url), config)
        snapshot = await graph.aget_state(config)
        assert _interrupt_reason(snapshot) == "MODEL_CALL_FAILED"
        assert gateway.calls == 1
        await graph.ainvoke(await approved_resume(graph, config), config)
        snapshot = await graph.aget_state(config)
        assert snapshot.next == ()
        assert snapshot.values.get("repo_cards")
        assert gateway.calls == 2
        assert approved["n"] == 1
    finally:
        clear_context(task_id)


@pytest.mark.asyncio
async def test_node_passes_worker_arguments_without_touching_parent_env(
    engine, tmp_path, monkeypatch
):
    url = "https://github.com/example/worker"
    before = dict(os.environ)
    seen: dict[str, object] = {}
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: _settings(tmp_path),
    )

    class Adapter:
        async def ingest(self, repo_url: str, **kwargs):
            seen["url"] = repo_url
            seen["kwargs"] = kwargs
            return _digest(repo_url, {"README.md": "# demo\n", "src/main.py": "x=1\n"})

    task_id = "worker-args"
    register_context(
        task_id,
        _context(engine, task_id, Adapter(), _Gateway(), tmp_path, None),
    )
    try:
        result = await repo_ingest(_state(task_id, url))
    finally:
        clear_context(task_id)
    kwargs = seen["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["task_id"] == task_id
    assert kwargs["attempt_dir"]
    assert kwargs["snapshot_base"] == str(tmp_path / "chroma")
    assert kwargs["deadline"] > 0
    assert kwargs["worker_client"] is not None
    assert set(kwargs["settings_snapshot"]) == {
        "max_bytes",
        "include_patterns",
        "exclude_patterns",
    }
    assert result["repo_cards"]
    assert os.environ == before


class _SelectiveGateway(_Gateway):
    def __init__(self, fail_urls: set[str]) -> None:
        super().__init__()
        self.fail_urls = fail_urls

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        self.calls += 1
        blob = messages[0]["content"] if messages else ""
        if any(url in blob for url in self.fail_urls):
            from mo_api.adapters.model_gateway.gateway import ModelCallError

            raise ModelCallError("failed")
        return '{"project_type":"library","entrypoints":["src/main.py"],"risks":[]}'


def _pair_adapter(good: str, bad: str):
    content = {"README.md": "# demo\n", "src/main.py": "def main():\n    return 1\n"}

    class Adapter:
        async def ingest(self, repo_url: str, *, token: str | None = None):
            return _digest(repo_url, content).model_copy(update={"summary": repo_url})

    return Adapter()


@pytest.mark.asyncio
async def test_rejected_review_keeps_the_published_sibling(
    engine, tmp_path, monkeypatch
):
    good = "https://github.com/example/good"
    bad = "https://github.com/example/bad"
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: _settings(tmp_path),
    )
    task_id = "review-reject"
    _seed(engine, task_id, good, "owner-1")
    register_context(
        task_id,
        _context(
            engine,
            task_id,
            _pair_adapter(good, bad),
            _SelectiveGateway({bad}),
            tmp_path,
            1,
        ),
    )
    graph = _graph()
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        await _until_interrupt(graph, _state(task_id, [good, bad]), config)
        await graph.ainvoke(Command(resume={"approved": False}), config)
        snapshot = await graph.aget_state(config)
        cards = snapshot.values.get("repo_cards") or []
        evidence = snapshot.values.get("evidence_items") or []
        assert any(card.get("repo_url") == good for card in cards)
        assert any(item.get("source_uri") == good for item in evidence)
        assert snapshot.next == ()
    finally:
        clear_context(task_id)


@pytest.mark.asyncio
async def test_second_card_failure_interrupts_again_and_keeps_sibling(
    engine, tmp_path, monkeypatch
):
    good = "https://github.com/example/good"
    bad = "https://github.com/example/bad"
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: _settings(tmp_path),
    )
    task_id = "review-again"
    gateway = _SelectiveGateway({bad})
    _seed(engine, task_id, good, "owner-1")
    register_context(
        task_id,
        _context(engine, task_id, _pair_adapter(good, bad), gateway, tmp_path, 1),
    )
    graph = _graph()
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        await _until_interrupt(graph, _state(task_id, [good, bad]), config)
        calls_at_first_pause = gateway.calls
        await _until_interrupt(graph, await approved_resume(graph, config), config)
        snapshot = await graph.aget_state(config)
        assert snapshot.next == ("repo_ingest",)
        assert _interrupt_reason(snapshot) == "MODEL_CALL_FAILED"
        assert gateway.calls == calls_at_first_pause + 1
        await graph.ainvoke(Command(resume={"approved": False}), config)
        snapshot = await graph.aget_state(config)
        cards = snapshot.values.get("repo_cards") or []
        evidence = snapshot.values.get("evidence_items") or []
        assert any(card.get("repo_url") == good for card in cards)
        assert any(item.get("source_uri") == good for item in evidence)
    finally:
        clear_context(task_id)
