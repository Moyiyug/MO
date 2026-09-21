"""Short-transaction ingest manifest repository (F-004/F-009/R-004).

Each stage attempt is one UPDATE. The statement requires task EXECUTING, the
current lease owner, a still-future expiry, the record attempt, and
compare-and-swap on ``revision_counter``. A pure revision miss ends that
SQLite snapshot and reapplies only this stage's ``json_set``. Snapshot
completion re-reads the gzip and checks its content hash before the UPDATE.
Callers either let the method open the transaction or pass the session that
must commit it.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar, get_args

from sqlalchemy import and_, exists, func, or_, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session, select

from ..models.repo_ingest import (
    RepoIngestRecord,
    StageName,
    canonical_source_uri,
    resolve_revision,
)
from .repo_ingest_tables import RepoIngestRecordTable
from .repo_snapshot_store import RepoSnapshotError, RepoSnapshotStore
from .tables import ExecutionLeaseTable, TaskTable

_CAS_MERGE_LIMIT = 8

T = TypeVar("T")

_STAGE_ORDER = get_args(StageName)
_STAGE_NAMES = frozenset(_STAGE_ORDER)
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_JSON_FIELDS = frozenset({"selection", "metric_summary", "card_output"})
_TEXT_FIELDS = (
    "digest_hash",
    "snapshot_ref",
    "embedding_fingerprint",
    "candidate_collection",
    "published_collection",
    "card_id",
    "card_input_hash",
)


class RepoIngestConflict(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _empty_stages() -> dict[str, dict[str, object]]:
    return {
        name: {
            "status": "pending",
            "input_hash": None,
            "output_hash": None,
            "attempt": None,
            "started_at": None,
            "completed_at": None,
            "updated_at": None,
        }
        for name in _STAGE_ORDER
    }


def _canonical_config(config: object) -> tuple[dict, str]:
    if not isinstance(config, dict):
        raise RepoIngestConflict("INGEST_CONFIG_INVALID")
    try:
        raw = json.dumps(
            config, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        raise RepoIngestConflict("INGEST_CONFIG_INVALID") from None
    if not isinstance(parsed, dict):
        raise RepoIngestConflict("INGEST_CONFIG_INVALID")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return parsed, digest


def _safe_text(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or "/" in value
        or "\\" in value
        or ".." in value
    ):
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    return value


def _stage_name(stage: str) -> StageName:
    if stage not in _STAGE_NAMES:
        raise RepoIngestConflict("INGEST_STAGE_UNKNOWN")
    return stage  # type: ignore[return-value]


def _to_record(row: RepoIngestRecordTable) -> RepoIngestRecord:
    stages = row.stages
    if isinstance(stages, str):
        stages = json.loads(stages)
    return RepoIngestRecord(
        id=row.id,
        task_id=row.task_id,
        plan_version=row.plan_version,
        source_uri=row.source_uri,
        canonical_source_uri=row.canonical_source_uri,
        input_config=dict(row.input_config or {}),
        config_hash=row.config_hash,
        digest_hash=row.digest_hash,
        snapshot_ref=row.snapshot_ref,
        selection=row.selection,
        embedding_fingerprint=row.embedding_fingerprint,
        stages=stages or {},
        metric_summary=row.metric_summary,
        candidate_collection=row.candidate_collection,
        published_collection=row.published_collection,
        card_id=row.card_id,
        card_output=row.card_output,
        card_input_hash=row.card_input_hash,
        owner_id=row.owner_id,
        attempt_id=row.attempt_id,
        revision_counter=row.revision_counter,
        revision=row.revision,
        safe_error_code=row.safe_error_code,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class RepoIngestRepository:
    def __init__(
        self,
        engine,
        *,
        now: Callable[[], datetime] | None = None,
        snapshot_base: str | Path | None = None,
    ) -> None:
        self.engine = engine
        self._now = now or _utc_now
        self.snapshot_base = None if snapshot_base is None else Path(snapshot_base)

    def get_or_create(
        self,
        task_id: str,
        plan_version: int,
        source_uri: str,
        config: dict,
        *,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        if isinstance(plan_version, bool) or not isinstance(plan_version, int):
            raise RepoIngestConflict("INGEST_CONFIG_INVALID")
        return self._run(
            session,
            lambda db: self._get_or_create(
                db, task_id, plan_version, source_uri, config
            ),
        )

    def claim_stage(
        self,
        record_id: str,
        stage: str,
        owner_id: str,
        attempt_id: str,
        input_hash: str,
        *,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        stage_name = _stage_name(stage)
        safe_input = _safe_text(input_hash)
        safe_attempt = _safe_text(attempt_id)
        safe_owner = _safe_text(owner_id)
        return self._run(
            session,
            lambda db: self._claim_stage(
                db, record_id, stage_name, safe_owner, safe_attempt, safe_input
            ),
        )

    def complete_stage(
        self,
        record_id: str,
        stage: str,
        owner_id: str,
        attempt_id: str,
        expected_revision: int,
        output: Mapping[str, object],
        *,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        stage_name = _stage_name(stage)
        columns, output_hash = _output_columns(output)
        return self._run(
            session,
            lambda db: self._write_stage(
                db,
                record_id=record_id,
                stage=stage_name,
                owner_id=_safe_text(owner_id),
                attempt_id=_safe_text(attempt_id),
                expected_revision=expected_revision,
                attempt_must_match=True,
                stage_fields={
                    "status": "completed",
                    "output_hash": output_hash,
                    "attempt": _safe_text(attempt_id),
                    "completed_at": _as_utc(self._now()).isoformat(),
                    "updated_at": _as_utc(self._now()).isoformat(),
                },
                column_values=columns,
            ),
        )

    def mark_needs_review(
        self,
        record_id: str,
        stage: str,
        owner_id: str,
        attempt_id: str,
        safe_code: str,
        *,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        if not isinstance(safe_code, str) or _SAFE_CODE.fullmatch(safe_code) is None:
            raise RepoIngestConflict("INGEST_UNSAFE_ERROR")
        stage_name = _stage_name(stage)
        return self._run(
            session,
            lambda db: self._write_stage(
                db,
                record_id=record_id,
                stage=stage_name,
                owner_id=_safe_text(owner_id),
                attempt_id=_safe_text(attempt_id),
                expected_revision=None,
                attempt_must_match=True,
                stage_fields={
                    "status": "needs_review",
                    "attempt": _safe_text(attempt_id),
                    "updated_at": _as_utc(self._now()).isoformat(),
                },
                column_values={"safe_error_code": safe_code},
            ),
        )

    def list_by_task(
        self, task_id: str, *, session: Session | None = None
    ) -> list[RepoIngestRecord]:
        return self._run(session, lambda db: self._list_by_task(db, task_id))

    def _run(self, session: Session | None, fn: Callable[[Session], T]) -> T:
        if session is not None:
            self._prepare(session)
            return fn(session)
        with Session(self.engine) as owned:
            self._prepare(owned)
            try:
                result = fn(owned)
                owned.commit()
            except Exception:
                owned.rollback()
                raise
            return result

    def _prepare(self, session: Session) -> None:
        bind = session.get_bind()
        if bind is not None and bind.dialect.name == "sqlite":
            session.connection().exec_driver_sql("PRAGMA busy_timeout = 5000")

    def _get_or_create(
        self,
        session: Session,
        task_id: str,
        plan_version: int,
        source_uri: str,
        config: dict,
    ) -> RepoIngestRecord:
        try:
            canonical = canonical_source_uri(source_uri)
        except ValueError:
            raise RepoIngestConflict("INGEST_SOURCE_INVALID") from None
        stored_config, config_hash = _canonical_config(config)
        existing = self._find(session, task_id, plan_version, canonical)
        if existing is not None:
            if existing.config_hash != config_hash:
                raise RepoIngestConflict("INGEST_CONFIG_CHANGED")
            return _to_record(existing)

        declared = stored_config.get("revision")
        if not isinstance(declared, str):
            commit_sha = stored_config.get("commit")
            declared = commit_sha if isinstance(commit_sha, str) else None
        now = _as_utc(self._now())
        statement = sqlite_insert(RepoIngestRecordTable).values(
            id=uuid.uuid4().hex,
            task_id=task_id,
            plan_version=plan_version,
            source_uri=canonical,
            canonical_source_uri=canonical,
            input_config=stored_config,
            config_hash=config_hash,
            digest_hash=None,
            snapshot_ref=None,
            selection=None,
            embedding_fingerprint=None,
            stages=_empty_stages(),
            metric_summary=None,
            candidate_collection=None,
            published_collection=None,
            card_id=None,
            card_output=None,
            card_input_hash=None,
            owner_id=None,
            attempt_id=None,
            revision_counter=0,
            revision=resolve_revision(canonical, declared),
            safe_error_code=None,
            created_at=now,
            updated_at=now,
        )
        statement = statement.on_conflict_do_nothing(
            index_elements=["task_id", "plan_version", "canonical_source_uri"]
        )
        session.exec(statement)
        session.expire_all()
        created = self._find(session, task_id, plan_version, canonical)
        if created is None:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        if created.config_hash != config_hash:
            raise RepoIngestConflict("INGEST_CONFIG_CHANGED")
        return _to_record(created)

    def _claim_stage(
        self,
        session: Session,
        record_id: str,
        stage: StageName,
        owner_id: str,
        attempt_id: str,
        input_hash: str,
    ) -> RepoIngestRecord:
        now_text = _as_utc(self._now()).isoformat()
        return self._write_stage(
            session,
            record_id=record_id,
            stage=stage,
            owner_id=owner_id,
            attempt_id=attempt_id,
            expected_revision=None,
            attempt_must_match=False,
            stage_fields={
                "status": "running",
                "input_hash": input_hash,
                "attempt": attempt_id,
                "started_at": now_text,
                "updated_at": now_text,
            },
            column_values={"owner_id": owner_id, "attempt_id": attempt_id},
        )

    def _write_stage(
        self,
        session: Session,
        *,
        record_id: str,
        stage: StageName,
        owner_id: str,
        attempt_id: str,
        expected_revision: int | None,
        attempt_must_match: bool,
        stage_fields: dict[str, object],
        column_values: dict[str, object],
    ) -> RepoIngestRecord:
        if stage_fields.get("status") == "completed" and stage == "snapshot":
            self._require_snapshot_file(session, record_id, column_values)
        pairs: list[object] = []
        for key, value in stage_fields.items():
            pairs.append(f"$.{stage}.{key}")
            pairs.append(value)
        if attempt_must_match:
            attempt_clause = RepoIngestRecordTable.attempt_id == attempt_id
        else:
            # A new lease owner may bind their own attempt. The previous owner
            # cannot: their owner id still matches and the attempt does not.
            attempt_clause = or_(
                RepoIngestRecordTable.attempt_id.is_(None),
                RepoIngestRecordTable.attempt_id == attempt_id,
                and_(
                    RepoIngestRecordTable.owner_id.is_not(None),
                    RepoIngestRecordTable.owner_id != owner_id,
                ),
            )
        expected = expected_revision
        for _ in range(_CAS_MERGE_LIMIT):
            if expected is None:
                current = session.get(RepoIngestRecordTable, record_id)
                if current is None:
                    raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
                expected = current.revision_counter
            now = _as_utc(self._now())
            statement = (
                update(RepoIngestRecordTable)
                .where(RepoIngestRecordTable.id == record_id)
                .where(RepoIngestRecordTable.revision_counter == expected)
                .where(attempt_clause)
                .where(self._lease_matches(owner_id, now))
                .values(
                    revision_counter=RepoIngestRecordTable.revision_counter + 1,
                    updated_at=now,
                    stages=func.json_set(RepoIngestRecordTable.stages, *pairs),
                    **column_values,
                )
            )
            result = session.exec(statement)
            if result.rowcount == 1:
                session.expire_all()
                row = session.get(RepoIngestRecordTable, record_id)
                if row is None:
                    raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
                return _to_record(row)
            # End this snapshot so the next read can see the winning commit.
            # A pure revision miss reapplies only this stage's json_set.
            # Lease, attempt, or EXECUTING failure leaves the row unchanged.
            session.rollback()
            session.expire_all()
            row = session.get(RepoIngestRecordTable, record_id)
            if row is None or row.revision_counter == expected:
                raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
            expected = row.revision_counter
        raise RepoIngestConflict("INGEST_STAGE_CONFLICT")

    def _require_snapshot_file(
        self,
        session: Session,
        record_id: str,
        column_values: dict[str, object],
    ) -> None:
        ref = column_values.get("snapshot_ref")
        if not isinstance(ref, str) or self.snapshot_base is None:
            raise RepoSnapshotError("SNAPSHOT_INVALID")
        row = session.get(RepoIngestRecordTable, record_id)
        if row is None:
            raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
        RepoSnapshotStore(self.snapshot_base).verify_content_hash(row.task_id, ref)

    def _lease_matches(self, owner_id: str, now: datetime):
        return exists(
            select(TaskTable.id)
            .join(ExecutionLeaseTable, ExecutionLeaseTable.task_id == TaskTable.id)
            .where(TaskTable.id == RepoIngestRecordTable.task_id)
            .where(TaskTable.status == "EXECUTING")
            .where(ExecutionLeaseTable.owner_id == owner_id)
            .where(ExecutionLeaseTable.expires_at > now)
        )

    def _list_by_task(self, session: Session, task_id: str) -> list[RepoIngestRecord]:
        rows = session.exec(
            select(RepoIngestRecordTable)
            .where(RepoIngestRecordTable.task_id == task_id)
            .order_by(
                RepoIngestRecordTable.plan_version,
                RepoIngestRecordTable.canonical_source_uri,
            )
        ).all()
        return [_to_record(row) for row in rows]

    @staticmethod
    def _find(
        session: Session, task_id: str, plan_version: int, canonical: str
    ) -> RepoIngestRecordTable | None:
        return session.exec(
            select(RepoIngestRecordTable)
            .where(RepoIngestRecordTable.task_id == task_id)
            .where(RepoIngestRecordTable.plan_version == plan_version)
            .where(RepoIngestRecordTable.canonical_source_uri == canonical)
        ).first()


def _output_columns(output: Mapping[str, object]) -> tuple[dict[str, object], str]:
    if not isinstance(output, Mapping) or "output_hash" not in output:
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    output_hash = _safe_text(output.get("output_hash"))
    columns: dict[str, object] = {}
    for field in _TEXT_FIELDS:
        if field not in output:
            continue
        columns[field] = _safe_text(output.get(field))
    for field in _JSON_FIELDS:
        if field not in output:
            continue
        value = output.get(field)
        if value is None:
            columns[field] = None
            continue
        if not isinstance(value, dict):
            raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
        try:
            columns[field] = json.loads(
                json.dumps(value, sort_keys=True, ensure_ascii=False)
            )
        except (TypeError, ValueError):
            raise RepoIngestConflict("INGEST_OUTPUT_INVALID") from None
    return columns, output_hash
