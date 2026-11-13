"""Per-repo BudgetGrant: time checks, bounded approvals, and compute reservation."""

from __future__ import annotations

from mo_api.tests.step_approval_helpers import approved_resume
from mo_api.models.step_approval import capture_step_scope

import pytest
from langgraph.types import Command
from sqlmodel import Session

from mo_api.models.repo import RepoDigest
from mo_api.tests.helpers.repo_ingest import (
    AllowExecutionGuard,
    DeterministicFakeEmbeddingFunction,
)
from mo_api.tests.unit.test_repo_ingest_node_followthrough import (
    _Gateway,
    _context,
    _digest,
    _graph,
    _interrupt_reason,
    _seed,
    _settings,
    _state,
    _until_interrupt,
)

_ALLOW = AllowExecutionGuard()


def _content(*paths: str) -> dict[str, str]:
    return {path: f"{path}\n" for path in paths}


def _repo(url: str, content: dict[str, str]) -> RepoDigest:
    return RepoDigest(
        summary="summary",
        tree="\n".join(sorted(content)),
        content=content,
        source_uri=url,
    )


def _interrupt_value(snapshot) -> dict:
    for task in snapshot.tasks or ():
        for item in task.interrupts or ():
            value = getattr(item, "value", None)
            if isinstance(value, dict):
                return value
    raise AssertionError("interrupt payload missing")


def _extra_seconds(record) -> float:
    budget = getattr(record, "budget", None) or {}
    if not isinstance(budget, dict):
        return 0.0
    total = 0.0
    for item in budget.get("approvals") or []:
        if isinstance(item, dict):
            total += float(item.get("seconds_added") or 0.0)
    return total


def _record_map(engine, task_id: str) -> dict[str, object]:
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    return {
        record.canonical_source_uri: record
        for record in RepoIngestRepository(engine).list_by_task(task_id)
    }


class _StepClock:
    def __init__(self, step: float = 1.5) -> None:
        self.step = step
        self.value = 0.0

    def __call__(self) -> float:
        current = self.value
        self.value += self.step
        return current


class _CountingEmbedder:
    def __init__(self) -> None:
        self.inner = DeterministicFakeEmbeddingFunction()
        self.calls = 0
        self.sizes: list[int] = []

    def name(self) -> str:
        return self.inner.name()

    def get_config(self) -> dict[str, int]:
        return self.inner.get_config()

    def __call__(self, texts: list[str]):
        self.calls += 1
        self.sizes.append(len(texts))
        return self.inner(texts)


def _lease_record(engine, task_id: str, url: str, *, max_chunks: int):
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository
    from mo_api.storage.repositories import ExecutionLeaseRepository
    from mo_api.storage.tables import TaskTable

    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="budget",
                repo_urls=[url],
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, "owner-1", ttl_seconds=120)
    repo = RepoIngestRepository(engine)
    record = repo.get_or_create(
        task_id,
        1,
        url,
        {"policy": "full", "max_chunks": max_chunks, "policy_version": "index-policy-v1"},
    )
    claimed = repo.claim_stage(record.id, "snapshot", "owner-1", "attempt-b", "snap-hash")
    return repo, claimed


def _grant_for(record, *, approved_seconds: float, seconds_per_chunk: float, max_chunks: int):
    from mo_api.models.repo_ingest import BudgetGrant

    return BudgetGrant(
        schema_version=1,
        task_id=record.task_id,
        plan_version=record.plan_version,
        canonical_source_uri=record.canonical_source_uri,
        attempt_id=record.attempt_id or "attempt-b",
        approved_seconds=approved_seconds,
        seconds_per_chunk=seconds_per_chunk,
        max_chunks=max_chunks,
        elapsed_seconds=0.0,
        reserved_chunks=0,
        approvals=[],
    )


def _ledger(repo, record, grant):
    from mo_api.storage.repo_ingest_repository import BudgetLedger

    return BudgetLedger(repo, record, grant, "owner-1")


def test_full_policy_time_bound_raises_unless_budget_omitted() -> None:
    from mo_api.services.repo_index_policy import (
        IndexExpansionApprovalRequired,
        select_index_content,
    )

    url = "https://github.com/example/full-budget"
    content = _content("README.md", "src/main.py", "docs/guide.md")
    digest = _repo(url, content)
    with pytest.raises(IndexExpansionApprovalRequired) as caught:
        select_index_content(
            digest,
            "检查入口与安装方式",
            5000,
            "full",
            approved_seconds=1,
            seconds_per_chunk=100,
            elapsed_seconds=0,
        )
    assert caught.value.code == "INDEX_EXPANSION_APPROVAL_REQUIRED"
    open_selection = select_index_content(
        digest, "检查入口与安装方式", 5000, "full"
    )
    assert set(open_selection.selected_paths) == set(content)
    assert open_selection.deferred_paths == ()


def test_tiered_selection_time_bound_raises_before_expand(monkeypatch) -> None:
    from mo_api.services import repo_index_policy as policy

    def _expand_must_not_run(*_args, **_kwargs):
        raise AssertionError("tiered time check waited for _expand")

    monkeypatch.setattr(policy, "_expand", _expand_must_not_run)
    url = "https://github.com/example/tiered-budget"
    content = _content("README.md", "LICENSE", "pyproject.toml", "src/main.py")
    digest = _repo(url, content)
    with pytest.raises(policy.IndexExpansionApprovalRequired) as caught:
        policy.select_index_content(
            digest,
            "检查入口与安装方式",
            5000,
            "tiered",
            approved_seconds=1,
            seconds_per_chunk=100,
            elapsed_seconds=0.0,
        )
    assert caught.value.code == "INDEX_EXPANSION_APPROVAL_REQUIRED"


def test_expand_fallback_raises_and_exact_fit_is_allowed() -> None:
    from mo_api.services.repo_index_policy import (
        IndexExpansionApprovalRequired,
        select_index_content,
    )

    digest = _repo("https://github.com/example/expand-budget", _content("README.md", "src/main.py"))
    opened = select_index_content(digest, "???", 5000, "tiered")
    assert opened.requires_full is True
    estimated = opened.estimated_chunks
    exact = select_index_content(
        digest,
        "???",
        1,
        "tiered",
        approved_seconds=estimated,
        seconds_per_chunk=1,
        elapsed_seconds=0,
    )
    assert exact.requires_full is True
    assert set(exact.selected_paths) == set(digest.content)
    with pytest.raises(IndexExpansionApprovalRequired) as caught:
        select_index_content(
            digest,
            "???",
            1,
            "tiered",
            approved_seconds=estimated - 1,
            seconds_per_chunk=1,
            elapsed_seconds=0,
        )
    assert caught.value.code == "INDEX_EXPANSION_APPROVAL_REQUIRED"


@pytest.mark.asyncio
async def test_second_repo_interrupts_after_first_approval(engine, tmp_path, monkeypatch):
    url_a = "https://github.com/example/expand-a"
    url_b = "https://github.com/example/expand-b"
    content = _content("README.md", "LICENSE", "src/main.py")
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

    task_id = "budget-two-repos"
    _seed(engine, task_id, url_a, "owner-1")
    register = _context(engine, task_id, Adapter(), _Gateway(), tmp_path, 1)
    from mo_api.workflows.execute_context import clear_context, register_context

    register_context(task_id, register)
    graph = _graph()
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        await _until_interrupt(graph, _state(task_id, [url_a, url_b]), config)
        first = await graph.aget_state(config)
        assert _interrupt_reason(first) == "INDEX_EXPANSION_APPROVAL_REQUIRED"
        await graph.ainvoke(await approved_resume(graph, config), config)
        second = await graph.aget_state(config)
        assert second.next == ("repo_ingest",)
        payload = _interrupt_value(second)
        assert payload["action"] == "index_expansion"
        assert payload["requires_approval"] is True
        assert payload["reason"] == "INDEX_EXPANSION_APPROVAL_REQUIRED"
        assert payload["repo"] == url_b
        assert payload["attempt_id"]
        assert payload["shortfall_seconds"] > 0
        records = _record_map(engine, task_id)
        assert _extra_seconds(records[url_b]) == 0
        assert _extra_seconds(records[url_a]) > 0
        first_extra = _extra_seconds(records[url_a])
        await graph.ainvoke(await approved_resume(graph, config), config)
        done = await graph.aget_state(config)
        assert done.next == ()
        assert done.values.get("repo_cards")
        records = _record_map(engine, task_id)
        assert _extra_seconds(records[url_a]) == first_extra
        assert _extra_seconds(records[url_b]) > 0
        assert records[url_b].card_id
        assert records[url_a].card_id
    finally:
        clear_context(task_id)


@pytest.mark.asyncio
async def test_cache_hits_reserve_no_chunks(engine, tmp_path):
    from mo_api.models.repo_ingest import RepoIdentity
    from mo_api.storage.repo_chunking import iter_chunks
    from mo_api.storage.vector_store import TaskVectorStore

    url = "https://github.com/example/hits"
    task_id = "budget-hits"
    repo, record = _lease_record(engine, task_id, url, max_chunks=32)
    identity = RepoIdentity(task_id, 1, url, "digest-hits", None)
    chunks = list(iter_chunks(identity, _content("README.md", "src/main.py", "docs/guide.md")))
    embedder = _CountingEmbedder()
    store = TaskVectorStore(
        task_id,
        persist_dir=str(tmp_path / "chroma"),
        embedding_function=embedder,
        plan_version=1,
    )
    await store.build_candidate(record.id, identity, iter(chunks), "attempt-1", guard=_ALLOW)
    assert embedder.calls >= 1
    warmed = embedder.calls
    grant = _grant_for(record, approved_seconds=180, seconds_per_chunk=0.05, max_chunks=32)
    ledger = _ledger(repo, record, grant)
    await store.build_candidate(
        record.id,
        identity,
        iter(chunks),
        "attempt-2",
        guard=_ALLOW,
        compute_grant=ledger,
        clock=_StepClock(),
    )
    assert embedder.calls == warmed
    assert store.embedding_stats.computed == 0
    assert ledger.grant.reserved_chunks == 0


@pytest.mark.asyncio
async def test_compute_budget_stops_after_first_miss_batch(engine, tmp_path):
    from mo_api.models.repo_ingest import RepoIdentity
    from mo_api.storage.repo_chunking import iter_chunks
    from mo_api.storage.vector_store import RepoVectorError, TaskVectorStore

    url = "https://github.com/example/misses"
    task_id = "budget-misses"
    repo, record = _lease_record(engine, task_id, url, max_chunks=32)
    identity = RepoIdentity(task_id, 1, url, "digest-miss", None)
    content = {f"f{index}.txt": f"body-{index}-unique" for index in range(40)}
    chunks = list(iter_chunks(identity, content))
    assert len(chunks) == 40
    embedder = _CountingEmbedder()
    store = TaskVectorStore(
        task_id,
        persist_dir=str(tmp_path / "chroma"),
        embedding_function=embedder,
        plan_version=1,
    )
    grant = _grant_for(record, approved_seconds=180, seconds_per_chunk=0.05, max_chunks=32)
    ledger = _ledger(repo, record, grant)
    clock = _StepClock()
    with pytest.raises(RepoVectorError) as caught:
        await store.build_candidate(
            record.id,
            identity,
            iter(chunks),
            record.attempt_id,
            guard=_ALLOW,
            compute_grant=ledger,
            clock=clock,
        )
    assert caught.value.code == "EMBEDDING_COMPUTE_BUDGET_EXCEEDED"
    assert embedder.calls == 1
    assert embedder.sizes == [32]
    fresh = repo.list_by_task(task_id)[0]
    assert fresh.budget["reserved_chunks"] == 32
    assert fresh.budget["elapsed_seconds"] == 1.5


@pytest.mark.asyncio
async def test_identical_batch_reserves_every_source_chunk(engine, tmp_path):
    from mo_api.models.repo_ingest import RepoIdentity
    from mo_api.storage.repo_chunking import iter_chunks
    from mo_api.storage.vector_store import TaskVectorStore

    url = "https://github.com/example/dup-budget"
    task_id = "budget-dup"
    repo, record = _lease_record(engine, task_id, url, max_chunks=32)
    identity = RepoIdentity(task_id, 1, url, "digest-dup", None)
    text = "same-text\n"
    content = {f"f{index}.txt": text for index in range(32)}
    chunks = list(iter_chunks(identity, content))
    assert len(chunks) == 32
    assert len({chunk.id for chunk in chunks}) == 32
    assert len({chunk.content_hash for chunk in chunks}) == 1
    embedder = _CountingEmbedder()
    store = TaskVectorStore(
        task_id,
        persist_dir=str(tmp_path / "chroma"),
        embedding_function=embedder,
        plan_version=1,
    )
    grant = _grant_for(record, approved_seconds=180, seconds_per_chunk=0.05, max_chunks=32)
    ledger = _ledger(repo, record, grant)
    candidate = await store.build_candidate(
        record.id,
        identity,
        iter(chunks),
        record.attempt_id,
        guard=_ALLOW,
        compute_grant=ledger,
    )
    assert embedder.calls == 1
    assert embedder.sizes == [1]
    fresh = repo.list_by_task(task_id)[0]
    assert fresh.budget["reserved_chunks"] == 32
    view = store.read_candidate(candidate.collection_name)
    assert view is not None
    assert set(view.ids) == {chunk.id for chunk in chunks}
    assert len(view.ids) == 32


@pytest.mark.asyncio
async def test_reloaded_grant_keeps_elapsed_and_reserved(engine, tmp_path):
    from mo_api.models.repo_ingest import BudgetGrant, RepoIdentity
    from mo_api.storage.repo_chunking import iter_chunks
    from mo_api.storage.repo_ingest_tables import RepoIngestRecordTable
    from mo_api.storage.vector_store import RepoVectorError, TaskVectorStore

    url = "https://github.com/example/reload"
    task_id = "budget-reload"
    repo, record = _lease_record(engine, task_id, url, max_chunks=32)
    identity = RepoIdentity(task_id, 1, url, "digest-reload", None)
    content = {f"f{index}.txt": f"reload-{index}-unique" for index in range(40)}
    chunks = list(iter_chunks(identity, content))
    store = TaskVectorStore(
        task_id,
        persist_dir=str(tmp_path / "chroma"),
        embedding_function=_CountingEmbedder(),
        plan_version=1,
    )
    grant = _grant_for(record, approved_seconds=180, seconds_per_chunk=0.05, max_chunks=32)
    ledger = _ledger(repo, record, grant)
    with pytest.raises(RepoVectorError):
        await store.build_candidate(
            record.id,
            identity,
            iter(chunks),
            record.attempt_id,
            guard=_ALLOW,
            compute_grant=ledger,
            clock=_StepClock(),
        )
    with Session(engine) as session:
        row = session.get(RepoIngestRecordTable, record.id)
        raw = row.budget
    loaded = BudgetGrant.model_validate(raw)
    again = _load_persisted_grant(engine, task_id)
    assert loaded.reserved_chunks == 32
    assert loaded.elapsed_seconds == 1.5
    assert again.reserved_chunks == 32
    assert again.elapsed_seconds == 1.5
    assert loaded.reserved_chunks != 0
    assert loaded.elapsed_seconds != 0


def _load_persisted_grant(engine, task_id: str):
    from mo_api.models.repo_ingest import BudgetGrant
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    record = RepoIngestRepository(engine).list_by_task(task_id)[0]
    return BudgetGrant.model_validate(record.budget)


@pytest.mark.asyncio
async def test_reject_adds_no_approval_and_does_not_publish(engine, tmp_path, monkeypatch):
    url = "https://github.com/example/reject-budget"
    content = _content("README.md", "LICENSE", "src/main.py")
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

    task_id = "budget-reject"
    _seed(engine, task_id, url, "owner-1")
    from mo_api.workflows.execute_context import clear_context, register_context

    register_context(task_id, _context(engine, task_id, Adapter(), _Gateway(), tmp_path, 1))
    graph = _graph()
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        await _until_interrupt(graph, _state(task_id, url), config)
        paused = await graph.aget_state(config)
        payload = _interrupt_value(paused)
        assert payload["action"] == "index_expansion"
        assert payload["requires_approval"] is True
        assert payload["reason"] == "INDEX_EXPANSION_APPROVAL_REQUIRED"
        assert payload["repo"] == url
        assert payload["attempt_id"]
        assert payload["shortfall_chunks"] > 0
        assert payload["shortfall_seconds"] > 0
        await graph.ainvoke(Command(resume={"approved": False}), config)
        done = await graph.aget_state(config)
        assert done.next == ()
        errors = done.values.get("errors") or []
        assert any(item.get("msg") == "index expansion rejected" for item in errors)
        record = _record_map(engine, task_id)[url]
        assert record.card_id is None
        assert record.published_collection is None
        assert _extra_seconds(record) == 0
        approvals = (record.budget or {}).get("approvals") if isinstance(record.budget, dict) else []
        assert not approvals
    finally:
        clear_context(task_id)


def test_same_approval_id_does_not_double_add(engine) -> None:
    from mo_api.models.repo_ingest import BudgetApproval
    from mo_api.storage.repo_ingest_repository import RepoIngestConflict

    url = "https://github.com/example/approval-id"
    task_id = "budget-approval-id"
    repo, record = _lease_record(engine, task_id, url, max_chunks=4)
    grant = _grant_for(record, approved_seconds=1, seconds_per_chunk=1, max_chunks=4)
    scope = dict(
        task_id=grant.task_id,
        plan_version=grant.plan_version,
        canonical_source_uri=grant.canonical_source_uri,
        attempt_id=grant.attempt_id,
    )
    first_id = f"{record.revision_counter}:INDEX_EXPANSION_APPROVAL_REQUIRED"
    first = BudgetApproval(
        approval_id=first_id,
        chunks_added=2,
        seconds_added=10,
        **scope,
    )
    assert grant.apply_approval(first) is True
    assert grant.apply_approval(first) is False
    assert grant.extra_seconds() == 10
    saved = repo.save_budget(
        record.id,
        "owner-1",
        record.attempt_id,
        record.revision_counter,
        grant.model_dump(mode="json"),
    )
    assert saved.budget["schema_version"] == 1
    assert _extra_seconds(saved) == 10
    reloaded = _grant_for_row(saved)
    assert reloaded.apply_approval(first) is False
    assert reloaded.extra_seconds() == 10
    second = BudgetApproval(
        approval_id=f"{saved.revision_counter}:INDEX_EXPANSION_APPROVAL_REQUIRED",
        chunks_added=1,
        seconds_added=4,
        **scope,
    )
    assert reloaded.apply_approval(second) is True
    assert reloaded.extra_seconds() == 14
    stored = repo.save_budget(
        saved.id,
        "owner-1",
        saved.attempt_id,
        saved.revision_counter,
        reloaded.model_dump(mode="json"),
    )
    assert _extra_seconds(stored) == 14
    with pytest.raises(RepoIngestConflict) as caught:
        repo.save_budget(
            stored.id,
            "owner-1",
            stored.attempt_id,
            record.revision_counter,
            stored.budget,
        )
    assert caught.value.code == "INGEST_STAGE_CONFLICT"
    fresh = _record_map(engine, task_id)[url]
    assert _extra_seconds(fresh) == 14
    assert fresh.revision_counter == stored.revision_counter


def _grant_for_row(record):
    from mo_api.models.repo_ingest import BudgetGrant

    return BudgetGrant.model_validate(record.budget)


@pytest.mark.asyncio
async def test_startup_recovery_does_not_apply_repo_a_approval_to_repo_b(
    engine, tmp_path, monkeypatch, execute_graph
):
    """Crash after A's top-up while the step is still RESUME_PENDING.

    ExecutionService startup recovery resends {"approved": true}. That resume
    must not top up or publish repo B.
    """
    import asyncio
    from datetime import datetime, timedelta, timezone

    from sqlalchemy.orm.attributes import flag_modified
    from sqlmodel import Session

    from mo_api.models.execution_control import InterruptKind, InterruptStatus
    from mo_api.services.event_bus import EventBus
    from mo_api.services.execution_service import ExecutionService
    from mo_api.storage.repositories import PendingInterruptRepository
    from mo_api.storage.tables import ExecutionLeaseTable, PlanTable, TaskTable
    from mo_api.workflows.execute_context import clear_context, register_context

    url_a = "https://github.com/example/recover-a"
    url_b = "https://github.com/example/recover-b"
    content = _content("README.md", "LICENSE", "src/main.py")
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
        async def ingest(self, repo_url: str, **kwargs):
            return _digest(repo_url, content)

    task_id = "budget-recovery-handoff"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="检查入口与安装方式",
                repo_urls=[url_a, url_b],
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status="EXECUTING",
            )
        )
        session.add(
            PlanTable(
                id=f"{task_id}-plan",
                task_id=task_id,
                version=1,
                thread_id=f"exec:{task_id}",
                plan_data={"version": 1, "proposed_steps": []},
                approved=True,
            )
        )
        session.commit()
        from mo_api.storage.repositories import ExecutionLeaseRepository

        ExecutionLeaseRepository(session).acquire(task_id, "owner-1", ttl_seconds=120)

    register_context(
        task_id, _context(engine, task_id, Adapter(), _Gateway(), tmp_path, 1)
    )
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    state = _state(task_id, [url_a, url_b])
    try:
        async for _chunk in execute_graph.astream(state, config, stream_mode="updates"):
            pass
        paused = await execute_graph.aget_state(config)
        assert paused.next == ("repo_ingest",)
        assert _interrupt_value(paused)["repo"] == url_a
        checkpoint_identity = ExecutionService(EventBus())._step_interrupt_identity(
            task_id, "repo_ingest", paused
        )
    finally:
        clear_context(task_id)
    assert checkpoint_identity

    with Session(engine) as session:
        from mo_api.storage.repo_ingest_tables import RepoIngestRecordTable
        from sqlmodel import select

        row = session.exec(
            select(RepoIngestRecordTable).where(
                RepoIngestRecordTable.canonical_source_uri == url_a
            )
        ).first()
        assert row is not None
        attempt = row.attempt_id or "owner-1"
        row.card_id = "card-a"
        row.published_collection = "published-a"
        row.budget = {
            "schema_version": 1,
            "task_id": task_id,
            "plan_version": 1,
            "canonical_source_uri": url_a,
            "attempt_id": attempt,
            "approved_seconds": 1.0,
            "seconds_per_chunk": 100.0,
            "max_chunks": 1,
            "elapsed_seconds": 0.0,
            "reserved_chunks": 0,
            "approvals": [
                {
                    "approval_id": "2:INDEX_EXPANSION_APPROVAL_REQUIRED",
                    "chunks_added": 2,
                    "seconds_added": 299.0,
                    "task_id": task_id,
                    "plan_version": 1,
                    "canonical_source_uri": url_a,
                    "attempt_id": attempt,
                }
            ],
        }
        flag_modified(row, "budget")
        session.add(row)
        lease = session.get(ExecutionLeaseTable, task_id)
        assert lease is not None
        lease.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        session.add(lease)
        session.commit()
        pending = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="INDEX_EXPANSION_APPROVAL_REQUIRED",
            required_action="批准后才继续该仓库的未完成阶段",
            risk="medium",
            approval_scope=capture_step_scope(_interrupt_value(paused)).model_dump(mode="json"),
            idempotency_key=checkpoint_identity,
            status=InterruptStatus.WAITING_USER,
        )
        PendingInterruptRepository(session).mark_resume_pending(pending.id)

    before = _extra_seconds(_record_map(engine, task_id)[url_a])
    assert before == 299.0
    executor = ExecutionService(EventBus())
    assert await executor._recover_approved_step(task_id) is True
    background = executor._background_tasks[task_id]
    try:
        await asyncio.wait_for(background, timeout=60)
    except Exception:
        pass

    def _assert_b_untouched(records: dict) -> None:
        assert _extra_seconds(records[url_a]) == before
        repo_b = records.get(url_b)
        assert repo_b is None or _extra_seconds(repo_b) == 0
        assert repo_b is None or repo_b.card_id is None
        assert repo_b is None or repo_b.published_collection is None
        budget = getattr(repo_b, "budget", None) if repo_b is not None else None
        assert not (isinstance(budget, dict) and budget.get("resume_target"))

    records = _record_map(engine, task_id)
    _assert_b_untouched(records)

    with Session(engine) as session:
        still_pending = PendingInterruptRepository(session).get_active(task_id)
        if still_pending is not None:
            lease = session.get(ExecutionLeaseTable, task_id)
            if lease is not None:
                lease.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
                session.add(lease)
                session.commit()
    again = ExecutionService(EventBus())
    if still_pending is not None and still_pending.status is InterruptStatus.RESUME_PENDING:
        assert await again._recover_approved_step(task_id) is True
        follow = again._background_tasks[task_id]
        try:
            await asyncio.wait_for(follow, timeout=60)
        except Exception:
            pass
    else:
        assert await again._recover_approved_step(task_id) is False

    records = _record_map(engine, task_id)
    _assert_b_untouched(records)

    continued = ExecutionService(EventBus())
    assert continued._schedule_run(task_id, resume=False) is True
    try:
        await asyncio.wait_for(continued._background_tasks[task_id], timeout=60)
    except Exception:
        pass
    resumed = await execute_graph.aget_state(config)
    assert resumed.next == ("repo_ingest",)
    payload = _interrupt_value(resumed)
    assert payload["reason"] == "INDEX_EXPANSION_APPROVAL_REQUIRED"
    assert payload["repo"] == url_b
    assert payload["requires_approval"] is True
    _assert_b_untouched(_record_map(engine, task_id))


@pytest.mark.asyncio
async def test_recovery_does_not_give_prefix_repo_the_longer_uri_approval(
    engine, tmp_path, monkeypatch, execute_graph
):
    """`demo` must not match a pending key that ends with `demo-extra`."""
    import asyncio
    from datetime import datetime, timedelta, timezone

    from sqlalchemy.orm.attributes import flag_modified
    from sqlmodel import Session, select

    from mo_api.models.execution_control import InterruptKind, InterruptStatus
    from mo_api.services.event_bus import EventBus
    from mo_api.services.execution_service import ExecutionService
    from mo_api.storage.repo_ingest_tables import RepoIngestRecordTable
    from mo_api.storage.repositories import ExecutionLeaseRepository, PendingInterruptRepository
    from mo_api.storage.tables import ExecutionLeaseTable, PlanTable, TaskTable
    from mo_api.workflows.execute_context import clear_context, register_context

    url_long = "https://github.com/acme/demo-extra"
    url_short = "https://github.com/acme/demo"
    content = _content("README.md", "LICENSE", "src/main.py")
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
        async def ingest(self, repo_url: str, **kwargs):
            return _digest(repo_url, content)

    task_id = "budget-recovery-prefix"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="检查入口与安装方式",
                repo_urls=[url_long, url_short],
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status="EXECUTING",
            )
        )
        session.add(
            PlanTable(
                id=f"{task_id}-plan",
                task_id=task_id,
                version=1,
                thread_id=f"exec:{task_id}",
                plan_data={"version": 1, "proposed_steps": []},
                approved=True,
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, "owner-1", ttl_seconds=120)

    register_context(
        task_id, _context(engine, task_id, Adapter(), _Gateway(), tmp_path, 1)
    )
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        async for _chunk in execute_graph.astream(
            _state(task_id, [url_long, url_short]), config, stream_mode="updates"
        ):
            pass
        paused = await execute_graph.aget_state(config)
        assert paused.next == ("repo_ingest",)
        assert _interrupt_value(paused)["repo"] == url_long
        checkpoint_identity = ExecutionService(EventBus())._step_interrupt_identity(
            task_id, "repo_ingest", paused
        )
    finally:
        clear_context(task_id)
    assert checkpoint_identity

    with Session(engine) as session:
        row = session.exec(
            select(RepoIngestRecordTable).where(
                RepoIngestRecordTable.canonical_source_uri == url_long
            )
        ).first()
        assert row is not None
        attempt = row.attempt_id or "owner-1"
        row.card_id = "card-long"
        row.published_collection = "published-long"
        row.budget = {
            "schema_version": 1,
            "task_id": task_id,
            "plan_version": 1,
            "canonical_source_uri": url_long,
            "attempt_id": attempt,
            "approved_seconds": 1.0,
            "seconds_per_chunk": 100.0,
            "max_chunks": 1,
            "elapsed_seconds": 0.0,
            "reserved_chunks": 0,
            "approvals": [
                {
                    "approval_id": "2:INDEX_EXPANSION_APPROVAL_REQUIRED",
                    "chunks_added": 2,
                    "seconds_added": 299.0,
                    "task_id": task_id,
                    "plan_version": 1,
                    "canonical_source_uri": url_long,
                    "attempt_id": attempt,
                }
            ],
        }
        flag_modified(row, "budget")
        session.add(row)
        lease = session.get(ExecutionLeaseTable, task_id)
        assert lease is not None
        lease.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        session.add(lease)
        session.commit()
        pending = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="INDEX_EXPANSION_APPROVAL_REQUIRED",
            required_action="批准后才继续该仓库的未完成阶段",
            risk="medium",
            approval_scope=capture_step_scope(_interrupt_value(paused)).model_dump(mode="json"),
            idempotency_key=checkpoint_identity,
            status=InterruptStatus.WAITING_USER,
        )
        PendingInterruptRepository(session).mark_resume_pending(pending.id)

    from mo_api.workflows.nodes.repo_ingest import _pending_key_names_repo

    long_key = f"{task_id}:repo_ingest:ckpt:step-approval:{url_long}"
    short_key = f"{task_id}:repo_ingest:ckpt:step-approval:{url_short}"
    assert _pending_key_names_repo(long_key, url_short) is False
    assert _pending_key_names_repo(long_key, url_long) is True
    assert _pending_key_names_repo(short_key, url_short) is True

    long_extra = _extra_seconds(_record_map(engine, task_id)[url_long])
    assert long_extra == 299.0
    executor = ExecutionService(EventBus())
    assert await executor._recover_approved_step(task_id) is True
    try:
        await asyncio.wait_for(executor._background_tasks[task_id], timeout=60)
    except Exception:
        pass

    records = _record_map(engine, task_id)
    assert _extra_seconds(records[url_long]) == long_extra
    short = records.get(url_short)
    assert short is None or _extra_seconds(short) == 0
    assert short is None or short.card_id is None
    assert short is None or short.published_collection is None
    paused = await execute_graph.aget_state(config)
    assert paused.next == ("repo_ingest",)
    payload = _interrupt_value(paused)
    assert payload["reason"] == "INDEX_EXPANSION_APPROVAL_REQUIRED"
    assert payload["repo"] == url_short
    assert payload["requires_approval"] is True


