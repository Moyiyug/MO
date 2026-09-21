"""T2 ingest identity, stage manifest, and lease fencing (F-004/F-009/R-004)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, dataclass
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel

from mo_api.models.repo import RepoDigest
from mo_api.models.repo_ingest import (
    RepoIdentity,
    RepoIngestNeedsReview,
    StageMetric,
    canonical_source_uri,
    resolve_revision,
)
from mo_api.models.task import TaskCreateRequest
from mo_api.services.task_service import TaskService
from mo_api.storage.repo_ingest_repository import (
    RepoIngestConflict,
    RepoIngestRepository,
)
from mo_api.storage.repo_ingest_tables import RepoIngestRecordTable
from mo_api.storage.repo_snapshot_store import RepoSnapshotError, RepoSnapshotStore
from mo_api.storage.repositories import ExecutionLeaseRepository, TaskRepository
from mo_api.storage.tables import TaskTable


@dataclass
class MutableClock:
    value: datetime

    def now(self) -> datetime:
        return self.value

    def advance(self, *, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


def _task(engine, task_id: str, status: str = "EXECUTING") -> None:
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="ingest identity",
                repo_urls=["https://github.com/o/r"],
                paper_urls=[],
                output_language="zh",
                permissions={},
                status=status,
            )
        )
        session.commit()


def _lease(engine, task_id: str, owner_id: str, clock: MutableClock, ttl: int = 30) -> None:
    with Session(engine) as session:
        ExecutionLeaseRepository(session, now=clock.now).acquire(
            task_id, owner_id, ttl_seconds=ttl
        )


def _repo(
    engine,
    clock: MutableClock | None = None,
    snapshot_base=None,
) -> RepoIngestRepository:
    return RepoIngestRepository(
        engine,
        now=None if clock is None else clock.now,
        snapshot_base=snapshot_base,
    )


def test_frozen_contracts_reject_branch_as_revision() -> None:
    metric = StageMetric(stage="embed", elapsed_ms=1.5)
    assert metric.input_bytes == 0
    assert metric.chunks == 0
    assert metric.cache_hits == 0
    with pytest.raises(FrozenInstanceError):
        metric.elapsed_ms = 2.0  # type: ignore[misc]

    review = RepoIngestNeedsReview("CARD_NEEDS_REVIEW", "https://github.com/o/r")
    assert review.code == "CARD_NEEDS_REVIEW"
    assert review.repo_url == "https://github.com/o/r"
    assert str(review) == "CARD_NEEDS_REVIEW"

    assert canonical_source_uri("https://GitHub.com/Owner/Repo/") == (
        "https://github.com/Owner/Repo"
    )
    assert canonical_source_uri("https://github.com/Owner/Repo") == (
        "https://github.com/Owner/Repo"
    )
    assert canonical_source_uri("https://github.com/o/r.git") == "https://github.com/o/r"
    assert canonical_source_uri("https://github.com/o/R.git/") == "https://github.com/o/R"
    assert canonical_source_uri("https://github.com/o/r.git/tree/Main") == (
        "https://github.com/o/r/tree/Main"
    )
    assert canonical_source_uri("https://github.com/o/r?tab=readme") == (
        "https://github.com/o/r"
    )
    assert canonical_source_uri("https://github.com/o/r.git?tab=readme") == (
        "https://github.com/o/r"
    )
    with pytest.raises(ValueError, match="credential query"):
        canonical_source_uri("https://github.com/o/r?token=ghp_supersecret")
    tree = "https://github.com/o/r/tree/main"
    assert resolve_revision(tree, None) is None
    assert resolve_revision(tree, "main") is None
    sha = "a" * 40
    assert resolve_revision("https://github.com/o/r", sha) == sha
    identity = RepoIdentity(
        task_id="task-a",
        plan_version=1,
        source_uri=canonical_source_uri(tree),
        digest_hash=sha,
        revision=resolve_revision(tree, "main"),
    )
    assert identity.revision is None
    assert identity.source_uri.endswith("/tree/main")


def test_get_or_create_fixes_config_and_separates_source_uris(engine) -> None:
    _task(engine, "task-a")
    repo = _repo(engine)
    full = {"policy": "full", "max_chunks": 5000}
    first = repo.get_or_create(
        "task-a", 1, "https://GitHub.com/Owner/Repo/", full
    )
    again = repo.get_or_create("task-a", 1, "https://github.com/Owner/Repo", dict(full))

    assert first.id == again.id
    assert first.canonical_source_uri == "https://github.com/Owner/Repo"
    assert again.input_config == full
    assert again.config_hash == first.config_hash
    assert again.revision is None
    assert again.revision_counter == 0
    for name in (
        "ingest", "snapshot", "select", "split", "embed", "index", "card", "publish",
    ):
        stage = again.stages[name]
        assert stage["status"] == "pending"
        assert stage["input_hash"] is None
        assert stage["output_hash"] is None
        assert stage["attempt"] is None

    with pytest.raises(RepoIngestConflict) as changed:
        repo.get_or_create(
            "task-a",
            1,
            "https://github.com/Owner/Repo/",
            {"policy": "tiered", "max_chunks": 5000},
        )
    assert changed.value.code == "INGEST_CONFIG_CHANGED"
    assert str(changed.value) == "INGEST_CONFIG_CHANGED"

    preserved = repo.get_or_create("task-a", 1, "https://github.com/Owner/Repo", full)
    assert preserved.id == first.id
    assert preserved.input_config["policy"] == "full"
    assert preserved.revision_counter == 0

    branched = repo.get_or_create(
        "task-a",
        1,
        "https://github.com/o/r/tree/main",
        {"policy": "full", "branch": "main", "revision": "main"},
    )
    assert branched.id != first.id
    assert branched.canonical_source_uri.endswith("/tree/main")
    assert branched.revision is None

    same_bytes_a = repo.get_or_create(
        "task-a", 1, "https://github.com/o/a", {"files": {"README.md": "same"}}
    )
    same_bytes_b = repo.get_or_create(
        "task-a", 1, "https://github.com/o/b", {"files": {"README.md": "same"}}
    )
    assert same_bytes_a.id != same_bytes_b.id
    assert same_bytes_a.config_hash == same_bytes_b.config_hash

    alias = repo.get_or_create(
        "task-a", 1, "https://github.com/o/alias", {"policy": "full"}
    )
    alias_git = repo.get_or_create(
        "task-a", 1, "https://github.com/o/alias.git", {"policy": "full"}
    )
    alias_query = repo.get_or_create(
        "task-a", 1, "https://github.com/o/alias?tab=readme", {"policy": "full"}
    )
    assert alias.id == alias_git.id == alias_query.id
    assert alias.canonical_source_uri == "https://github.com/o/alias"
    with pytest.raises(RepoIngestConflict) as alias_changed:
        repo.get_or_create(
            "task-a",
            1,
            "https://github.com/o/alias.git?tab=readme",
            {"policy": "tiered"},
        )
    assert alias_changed.value.code == "INGEST_CONFIG_CHANGED"
    tree_alias = repo.get_or_create(
        "task-a",
        1,
        "https://github.com/o/alias.git/tree/Main",
        {"policy": "full"},
    )
    assert tree_alias.id != alias.id
    assert tree_alias.canonical_source_uri == "https://github.com/o/alias/tree/Main"
    before_secret = {row.id for row in repo.list_by_task("task-a")}
    with pytest.raises(RepoIngestConflict) as credential:
        repo.get_or_create(
            "task-a",
            1,
            "https://github.com/o/alias?token=ghp_supersecret",
            {"policy": "full"},
        )
    assert credential.value.code == "INGEST_SOURCE_INVALID"
    assert credential.value.__cause__ is None
    assert "ghp_supersecret" not in str(credential.value)
    assert {row.id for row in repo.list_by_task("task-a")} == before_secret
    assert all(
        "ghp_supersecret" not in row.source_uri
        and "token=" not in row.canonical_source_uri
        for row in repo.list_by_task("task-a")
    )

    replanned = repo.get_or_create(
        "task-a", 2, "https://github.com/Owner/Repo", {"policy": "tiered"}
    )
    assert replanned.id != first.id
    listed = repo.list_by_task("task-a")
    assert {row.id for row in listed} == {
        first.id,
        branched.id,
        same_bytes_a.id,
        same_bytes_b.id,
        alias.id,
        tree_alias.id,
        replanned.id,
    }
    assert repo.list_by_task("missing") == []


def test_unique_constraint_is_task_plan_and_canonical_uri(engine) -> None:
    now = datetime(2026, 9, 21, tzinfo=timezone.utc)
    with Session(engine) as session:
        session.add(
            RepoIngestRecordTable(
                id="row-1",
                task_id="task-a",
                plan_version=1,
                source_uri="https://GitHub.com/O/R/",
                canonical_source_uri="https://github.com/O/R",
                input_config={"policy": "full"},
                config_hash="hash-1",
                stages={},
                revision_counter=0,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
        session.add(
            RepoIngestRecordTable(
                id="row-2",
                task_id="task-a",
                plan_version=1,
                source_uri="https://github.com/O/R",
                canonical_source_uri="https://github.com/O/R",
                input_config={"policy": "full"},
                config_hash="hash-1",
                stages={},
                revision_counter=0,
                created_at=now,
                updated_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    assert "repo_ingest_records" in SQLModel.metadata.tables
    assert "tasks" in SQLModel.metadata.tables
    assert "execution_leases" in SQLModel.metadata.tables


def test_claim_stage_has_one_winner_across_independent_sessions(engine) -> None:
    clock = MutableClock(datetime(2026, 9, 21, tzinfo=timezone.utc))
    _task(engine, "task-race")
    _lease(engine, "task-race", "owner-a", clock)
    repo = _repo(engine, clock)
    record = repo.get_or_create(
        "task-race", 1, "https://github.com/o/r", {"policy": "full"}
    )
    barrier = Barrier(2)

    def contend(attempt_id: str) -> str:
        barrier.wait()
        with Session(engine) as session:
            try:
                repo.claim_stage(
                    record.id,
                    "snapshot",
                    "owner-a",
                    attempt_id,
                    "input-hash",
                    session=session,
                )
                session.commit()
                return "won"
            except RepoIngestConflict:
                session.rollback()
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(contend, ["attempt-1", "attempt-2"]))

    assert sorted(results) == ["conflict", "won"]
    fresh = repo.list_by_task("task-race")
    assert len(fresh) == 1
    assert fresh[0].revision_counter == 1
    assert fresh[0].attempt_id in {"attempt-1", "attempt-2"}
    assert fresh[0].stages["snapshot"]["status"] == "running"
    assert fresh[0].stages["snapshot"]["attempt"] == fresh[0].attempt_id
    assert fresh[0].stages["embed"]["status"] == "pending"


def test_expired_lease_stops_previous_owner_from_committing(engine) -> None:
    clock = MutableClock(datetime(2026, 9, 21, tzinfo=timezone.utc))
    _task(engine, "task-fence")
    _lease(engine, "task-fence", "owner-a", clock, ttl=30)
    repo = _repo(engine, clock)
    record = repo.get_or_create(
        "task-fence", 1, "https://github.com/o/r", {"policy": "full"}
    )
    claimed = repo.claim_stage(
        record.id, "snapshot", "owner-a", "attempt-a", "input-hash"
    )
    clock.advance(seconds=31)
    with Session(engine) as session:
        ExecutionLeaseRepository(session, now=clock.now).acquire(
            "task-fence", "owner-b", ttl_seconds=30
        )

    with pytest.raises(RepoIngestConflict) as blocked:
        repo.complete_stage(
            record.id,
            "embed",
            "owner-a",
            "attempt-a",
            claimed.revision_counter,
            {"output_hash": "should-not-land", "snapshot_ref": "ref-a", "digest_hash": "dig-a"},
        )
    assert blocked.value.code == "INGEST_STAGE_CONFLICT"
    stalled = repo.list_by_task("task-fence")[0]
    assert stalled.revision_counter == claimed.revision_counter
    assert stalled.attempt_id == "attempt-a"
    assert stalled.stages["snapshot"]["status"] == "running"
    assert stalled.snapshot_ref is None
    assert stalled.digest_hash is None

    taken = repo.claim_stage(
        record.id, "snapshot", "owner-b", "attempt-b", "input-hash"
    )
    assert taken.attempt_id == "attempt-b"
    assert taken.owner_id == "owner-b"
    assert taken.revision_counter == claimed.revision_counter + 1
    with pytest.raises(RepoIngestConflict):
        repo.complete_stage(
            record.id,
            "embed",
            "owner-a",
            "attempt-a",
            claimed.revision_counter,
            {"output_hash": "still-no"},
        )
    current = repo.list_by_task("task-fence")[0]
    assert current.attempt_id == "attempt-b"
    assert current.stages["snapshot"]["status"] == "running"
    assert current.stages["snapshot"]["output_hash"] is None
    assert current.revision_counter == taken.revision_counter


def test_stage_update_sql_fences_lease_attempt_and_revision(engine, tmp_path) -> None:
    clock = MutableClock(datetime(2026, 9, 21, tzinfo=timezone.utc))
    _task(engine, "task-sql")
    _lease(engine, "task-sql", "owner-a", clock)
    ref = RepoSnapshotStore(tmp_path).save(
        "task-sql",
        RepoDigest(
            summary="s",
            tree="README.md",
            content={"README.md": "说明"},
            source_uri="https://github.com/o/r",
        ),
    )
    repo = _repo(engine, clock, snapshot_base=tmp_path)
    record = repo.get_or_create(
        "task-sql", 1, "https://github.com/o/r", {"policy": "full"}
    )
    claimed = repo.claim_stage(
        record.id, "snapshot", "owner-a", "attempt-a", "input-hash"
    )
    updates: list[tuple[str, object]] = []

    def capture(conn, cursor, statement, parameters, context, executemany) -> None:
        if statement.lstrip().upper().startswith("UPDATE"):
            updates.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", capture)
    try:
        done = repo.complete_stage(
            record.id,
            "snapshot",
            "owner-a",
            "attempt-a",
            claimed.revision_counter,
            {
                "output_hash": "out-hash",
                "snapshot_ref": ref,
                "digest_hash": ref,
                "api_key": "sk-secret",
                "traceback": "Traceback secret",
            },
        )
    finally:
        event.remove(engine, "before_cursor_execute", capture)

    assert len(updates) == 1
    sql, parameters = updates[0]
    lowered = sql.lower()
    rendered = f"{sql}\n{parameters!r}"
    assert lowered.lstrip().startswith("update ")
    assert "update " not in lowered.lstrip()[len("update "):]
    assert ";" not in sql
    assert "owner_id" in lowered
    assert "expires_at" in lowered
    assert "revision_counter" in lowered
    assert "attempt_id" in lowered
    assert "executing" in rendered.lower()
    assert done.stages["snapshot"]["status"] == "completed"
    assert done.stages["snapshot"]["output_hash"] == "out-hash"
    assert done.stages["snapshot"]["input_hash"] == "input-hash"
    assert done.snapshot_ref == ref
    assert done.digest_hash == ref
    assert done.revision_counter == claimed.revision_counter + 1
    blob = str(done.model_dump())
    assert "sk-secret" not in blob
    assert "Traceback" not in blob
    assert "api_key" not in blob


def test_same_attempt_can_claim_next_stage_and_mark_needs_review(engine) -> None:
    clock = MutableClock(datetime(2026, 9, 21, tzinfo=timezone.utc))
    _task(engine, "task-stage")
    _lease(engine, "task-stage", "owner-a", clock)
    repo = _repo(engine, clock)
    record = repo.get_or_create(
        "task-stage", 1, "https://github.com/o/r", {"policy": "full"}
    )
    first = repo.claim_stage(
        record.id, "snapshot", "owner-a", "attempt-a", "snap-in"
    )
    second = repo.claim_stage(
        record.id, "card", "owner-a", "attempt-a", "card-in"
    )
    assert second.revision_counter == first.revision_counter + 1
    assert second.stages["snapshot"]["status"] == "running"
    assert second.stages["card"]["status"] == "running"

    reviewed = repo.mark_needs_review(
        record.id, "card", "owner-a", "attempt-a", "CARD_OUTPUT_MISSING"
    )
    assert reviewed.safe_error_code == "CARD_OUTPUT_MISSING"
    assert reviewed.stages["card"]["status"] == "needs_review"
    assert reviewed.stages["card"]["attempt"] == "attempt-a"
    assert "secret" not in str(reviewed.model_dump())

    with pytest.raises(RepoIngestConflict) as unsafe:
        repo.mark_needs_review(
            record.id,
            "card",
            "owner-a",
            "attempt-a",
            r"C:\Users\Admin\secret\trace.txt",
        )
    assert unsafe.value.code == "INGEST_UNSAFE_ERROR"
    assert repo.list_by_task("task-stage")[0].safe_error_code == "CARD_OUTPUT_MISSING"


def test_explicit_session_rollback_discards_uncommitted_claim(engine) -> None:
    clock = MutableClock(datetime(2026, 9, 21, tzinfo=timezone.utc))
    _task(engine, "task-tx")
    _lease(engine, "task-tx", "owner-a", clock)
    repo = _repo(engine, clock)
    record = repo.get_or_create(
        "task-tx", 1, "https://github.com/o/r", {"policy": "full"}
    )
    with Session(engine) as session:
        claimed = repo.claim_stage(
            record.id, "embed", "owner-a", "attempt-a", "embed-in", session=session
        )
        assert claimed.stages["embed"]["status"] == "running"
        session.rollback()

    fresh = repo.list_by_task("task-tx")[0]
    assert fresh.revision_counter == 0
    assert fresh.attempt_id is None
    assert fresh.stages["embed"]["status"] == "pending"


def test_stage_write_requires_executing_task(engine) -> None:
    clock = MutableClock(datetime(2026, 9, 21, tzinfo=timezone.utc))
    _task(engine, "task-plan", status="PLANNING")
    _lease(engine, "task-plan", "owner-a", clock)
    repo = _repo(engine, clock)
    record = repo.get_or_create(
        "task-plan", 1, "https://github.com/o/r", {"policy": "full"}
    )
    with pytest.raises(RepoIngestConflict) as caught:
        repo.claim_stage(record.id, "ingest", "owner-a", "attempt-a", "in")
    assert caught.value.code == "INGEST_STAGE_CONFLICT"
    assert repo.list_by_task("task-plan")[0].revision_counter == 0


def test_delete_bundle_removes_ingest_records(engine, valid_task_payload) -> None:
    with Session(engine) as session:
        service = TaskService(session)
        task = service.create_task(TaskCreateRequest.model_validate(valid_task_payload))
        task_id = task.task_id
    repo = _repo(engine)
    created = repo.get_or_create(
        task_id, 1, "https://github.com/owner/repo-a", {"policy": "full"}
    )
    with Session(engine) as session:
        threads = TaskRepository(session).delete_bundle(task_id)
        assert threads is not None
        assert session.get(RepoIngestRecordTable, created.id) is None


def test_contended_stage_completions_merge_without_recompute(engine) -> None:
    clock = MutableClock(datetime(2026, 9, 21, tzinfo=timezone.utc))
    _task(engine, "task-merge")
    _lease(engine, "task-merge", "owner-a", clock)
    repo = _repo(engine, clock)
    record = repo.get_or_create(
        "task-merge", 1, "https://github.com/o/r", {"policy": "full"}
    )
    repo.claim_stage(record.id, "card", "owner-a", "attempt-a", "card-in")
    claimed = repo.claim_stage(
        record.id, "index", "owner-a", "attempt-a", "index-in"
    )
    barrier = Barrier(2)
    calls = {"card": 0, "index": 0}

    def finish(item: tuple[str, str]) -> str:
        stage, output_hash = item
        barrier.wait()
        calls[stage] += 1
        repo.complete_stage(
            record.id,
            stage,
            "owner-a",
            "attempt-a",
            claimed.revision_counter,
            {"output_hash": output_hash},
        )
        return output_hash

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(finish, [("card", "card-out"), ("index", "index-out")]))

    assert sorted(results) == ["card-out", "index-out"]
    assert calls == {"card": 1, "index": 1}
    fresh = repo.list_by_task("task-merge")[0]
    assert fresh.stages["card"]["status"] == "completed"
    assert fresh.stages["index"]["status"] == "completed"
    assert fresh.stages["card"]["output_hash"] == "card-out"
    assert fresh.stages["index"]["output_hash"] == "index-out"
    assert fresh.stages["embed"]["status"] == "pending"
    assert fresh.stages["snapshot"]["status"] == "pending"
    assert fresh.revision_counter == claimed.revision_counter + 2


def test_bad_or_missing_snapshot_gzip_does_not_complete(engine, tmp_path) -> None:
    clock = MutableClock(datetime(2026, 9, 21, tzinfo=timezone.utc))
    _task(engine, "task-snap")
    _lease(engine, "task-snap", "owner-a", clock)
    repo = _repo(engine, clock, snapshot_base=tmp_path)
    record = repo.get_or_create(
        "task-snap", 1, "https://github.com/o/r", {"policy": "full"}
    )
    claimed = repo.claim_stage(
        record.id, "snapshot", "owner-a", "attempt-a", "input-hash"
    )
    missing_ref = "ab" * 32

    def _complete(ref: str) -> None:
        repo.complete_stage(
            record.id,
            "snapshot",
            "owner-a",
            "attempt-a",
            claimed.revision_counter,
            {"output_hash": "out-hash", "snapshot_ref": ref, "digest_hash": ref},
        )

    with pytest.raises(RepoSnapshotError) as missing:
        _complete(missing_ref)
    assert missing.value.code == "SNAPSHOT_INVALID"
    assert missing.value.__cause__ is None
    assert str(tmp_path) not in str(missing.value)
    assert "/" not in str(missing.value) and "\\" not in str(missing.value)

    bad_ref = "cd" * 32
    bad_path = (
        tmp_path / "task-snap" / "repo_ingest" / "snapshots" / f"{bad_ref}.json.gz"
    )
    bad_path.parent.mkdir(parents=True)
    bad_path.write_bytes(b"not-a-gzip")
    with pytest.raises(RepoSnapshotError) as corrupt:
        _complete(bad_ref)
    assert corrupt.value.code == "SNAPSHOT_INVALID"
    assert str(tmp_path) not in str(corrupt.value)

    stalled = repo.list_by_task("task-snap")[0]
    assert stalled.revision_counter == claimed.revision_counter
    assert stalled.stages["snapshot"]["status"] == "running"
    assert stalled.stages["snapshot"]["output_hash"] is None
    assert stalled.snapshot_ref is None

    good_ref = RepoSnapshotStore(tmp_path).save(
        "task-snap",
        RepoDigest(
            summary="s",
            tree="README.md",
            content={"README.md": "ok"},
            source_uri="https://github.com/o/r",
        ),
    )
    published = repo.complete_stage(
        record.id,
        "snapshot",
        "owner-a",
        "attempt-a",
        claimed.revision_counter,
        {
            "output_hash": "out-hash",
            "snapshot_ref": good_ref,
            "digest_hash": good_ref,
        },
    )
    assert published.stages["snapshot"]["status"] == "completed"
    assert published.snapshot_ref == good_ref
    assert published.revision_counter == claimed.revision_counter + 1

    card = repo.claim_stage(record.id, "card", "owner-a", "attempt-a", "card-in")
    done = repo.complete_stage(
        record.id,
        "card",
        "owner-a",
        "attempt-a",
        card.revision_counter,
        {"output_hash": "card-out"},
    )
    assert done.stages["card"]["status"] == "completed"
    assert done.stages["snapshot"]["status"] == "completed"
    assert done.revision_counter == card.revision_counter + 1
