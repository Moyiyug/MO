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

from pydantic import ValidationError
from sqlalchemy import and_, exists, func, or_, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import Session, select

from ..models.evidence import EvidenceItem
from ..models.repo import RepoCard
from ..models.repo_ingest import (
    BudgetGrant,
    RepoIngestRecord,
    SelectionManifest,
    StageName,
    canonical_source_uri,
    resolve_revision,
)
from .repo_ingest_tables import RepoIngestRecordTable
from .repo_snapshot_store import RepoSnapshotError, RepoSnapshotStore
from .tables import EvidenceTable, ExecutionLeaseTable, RepoCardTable, TaskTable

_CAS_MERGE_LIMIT = 8
_STAGE_ANNOTATION_KEYS = frozenset(
    {
        "recipe_id",
        "profile_id",
        "prompt_version",
        "request_dispatched",
        "card_mode",
    }
)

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


class _RevisionMoved(Exception):
    """Another writer won the revision. Retry this stage's fields only."""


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


def _stage_annotations(annotations: Mapping[str, str] | None) -> dict[str, str]:
    if not annotations:
        return {}
    extra: dict[str, str] = {}
    for key, value in annotations.items():
        if key not in _STAGE_ANNOTATION_KEYS:
            raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
        extra[key] = _safe_text(value)
    return extra


def _card_from_row(row: RepoCardTable) -> RepoCard:
    data = dict(row.card_data or {})
    data.setdefault("id", row.id)
    data.setdefault("task_id", row.task_id)
    data.setdefault("repo_url", row.repo_url)
    return RepoCard.model_validate(data)


def _find_evidence(
    session: Session,
    task_id: str,
    source_uri: str,
    locator: str | None,
) -> EvidenceTable | None:
    query = (
        select(EvidenceTable)
        .where(EvidenceTable.task_id == task_id)
        .where(EvidenceTable.source_uri == source_uri)
    )
    if locator is None:
        query = query.where(EvidenceTable.locator.is_(None))
    else:
        query = query.where(EvidenceTable.locator == locator)
    return session.exec(query).first()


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
        selection=_json_object(row.selection),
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
        budget=_budget_from_row(row.budget),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _json_object(value: object) -> dict | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if isinstance(value, dict):
        return value
    return None


def _budget_from_row(value: object) -> dict | None:
    return _json_object(value)


def _selection_payload(value: object) -> dict:
    if not isinstance(value, dict):
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    try:
        manifest = SelectionManifest.model_validate(value)
    except ValidationError:
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID") from None
    if manifest.schema_version != 1:
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    return json.loads(
        json.dumps(manifest.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    )


def _metric_number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    return float(value)


def _metric_count(value: object) -> int:
    if isinstance(value, bool) or type(value) is not int or value < 0:
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    return value


def _metric_payload(value: object) -> dict:
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    task_id = value.get("task_id")
    canonical = value.get("canonical_source_uri")
    attempt = value.get("attempt_id")
    plan_version = value.get("plan_version")
    stages_in = value.get("stages")
    if (
        not isinstance(task_id, str)
        or not task_id
        or not isinstance(canonical, str)
        or not canonical
        or not isinstance(attempt, str)
        or not attempt
        or isinstance(plan_version, bool)
        or not isinstance(plan_version, int)
        or not isinstance(stages_in, dict)
    ):
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    stages: dict[str, dict[str, object]] = {}
    for name, raw in stages_in.items():
        if name not in _STAGE_NAMES or not isinstance(raw, dict):
            raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
        stages[name] = {
            "elapsed_ms": _metric_number(raw.get("elapsed_ms")),
            "failed": bool(raw.get("failed")),
            "cancelled": bool(raw.get("cancelled")),
            "hit": _metric_count(raw.get("hit")),
            "computed": _metric_count(raw.get("computed")),
            "requested": _metric_count(raw.get("requested")),
            "finished": bool(raw.get("finished")),
        }
    payload: dict[str, object] = {
        "schema_version": 1,
        "task_id": task_id,
        "plan_version": plan_version,
        "canonical_source_uri": canonical,
        "attempt_id": attempt,
        "stages": stages,
    }
    if "wall_clock_ms" in value and value.get("wall_clock_ms") is not None:
        payload["wall_clock_ms"] = _metric_number(value.get("wall_clock_ms"))
    return payload


def _budget_payload(value: object) -> dict:
    if not isinstance(value, dict):
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    try:
        grant = BudgetGrant.model_validate(value)
    except ValidationError:
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID") from None
    if grant.schema_version != 1:
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    return json.loads(json.dumps(grant.model_dump(mode="json"), ensure_ascii=False))


class BudgetLedger:
    """Grant mutations the vector store commits with the record's revision."""

    def __init__(self, repository, record, grant: BudgetGrant, owner_id: str) -> None:
        self.repository = repository
        self.record = record
        self.grant = grant
        self.owner_id = owner_id

    def covers(self, count: int) -> bool:
        return self.grant.covers(count)

    def reserve(self, count: int) -> None:
        self.grant.reserve_chunks(count)

    def add_elapsed(self, seconds: float) -> None:
        self.grant.add_elapsed(seconds)

    def commit(self) -> None:
        attempt = self.record.attempt_id
        if not isinstance(attempt, str) or not attempt:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        saved = self.repository.save_budget(
            self.record.id,
            self.owner_id,
            attempt,
            self.record.revision_counter,
            self.grant.model_dump(mode="json"),
        )
        self.record = saved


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
        annotations: Mapping[str, str] | None = None,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        stage_name = _stage_name(stage)
        safe_input = _safe_text(input_hash)
        safe_attempt = _safe_text(attempt_id)
        safe_owner = _safe_text(owner_id)
        extra = _stage_annotations(annotations)
        return self._run(
            session,
            lambda db: self._claim_stage(
                db,
                record_id,
                stage_name,
                safe_owner,
                safe_attempt,
                safe_input,
                extra,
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

    def record_card_dispatch(
        self,
        record_id: str,
        owner_id: str,
        attempt_id: str,
        *,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        """Mark the card request as sent. The model call comes after this commit."""
        now_text = _as_utc(self._now()).isoformat()
        return self._run(
            session,
            lambda db: self._write_stage(
                db,
                record_id=record_id,
                stage="card",
                owner_id=_safe_text(owner_id),
                attempt_id=_safe_text(attempt_id),
                expected_revision=None,
                attempt_must_match=True,
                stage_fields={
                    "request_dispatched": "1",
                    "updated_at": now_text,
                },
                column_values={},
            ),
        )

    def mark_stage_failed(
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
        now_text = _as_utc(self._now()).isoformat()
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
                    "status": "failed",
                    "attempt": _safe_text(attempt_id),
                    "updated_at": now_text,
                },
                column_values={"safe_error_code": safe_code},
            ),
        )

    def approve_stage_review(
        self,
        record_id: str,
        stage: str,
        owner_id: str,
        attempt_id: str,
        *,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        """Clear needs_review so a later claim may call the model. Does not call it."""
        stage_name = _stage_name(stage)
        safe_owner = _safe_text(owner_id)
        safe_attempt = _safe_text(attempt_id)
        now_text = _as_utc(self._now()).isoformat()

        def _approve(db: Session) -> RepoIngestRecord:
            row = db.get(RepoIngestRecordTable, record_id)
            if row is None:
                raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
            stages = row.stages
            if isinstance(stages, str):
                stages = json.loads(stages)
            if not isinstance(stages, dict):
                stages = {}
            current = stages.get(stage_name) or {}
            if current.get("status") != "needs_review" or row.attempt_id != safe_attempt:
                raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
            return self._write_stage(
                db,
                record_id=record_id,
                stage=stage_name,
                owner_id=safe_owner,
                attempt_id=safe_attempt,
                expected_revision=None,
                attempt_must_match=True,
                stage_fields={
                    "status": "pending",
                    "request_dispatched": "0",
                    "attempt": None,
                    "updated_at": now_text,
                },
                column_values={"attempt_id": None, "safe_error_code": None},
            )

        return self._run(session, _approve)

    def publish_card(
        self,
        record_id: str,
        owner_id: str,
        *,
        card: RepoCard,
        evidence: list[EvidenceItem],
        published_collection: str,
        embedding_fingerprint: str,
        candidate_collection: str,
        publish_output_hash: str,
        card_input_hash: str,
        card_mode: str,
        before_commit: Callable[[Session], None] | None = None,
    ) -> RepoCard:
        """Insert evidence and the card, then set card_id and published_collection.

        One transaction. A revision miss rolls it back and retries only these
        fields. ``before_commit`` runs after the writes and before commit.
        """
        safe_owner = _safe_text(owner_id)
        collection = _safe_text(published_collection)
        fingerprint = _safe_text(embedding_fingerprint)
        candidate_name = _safe_text(candidate_collection)
        output_hash = _safe_text(publish_output_hash)
        input_hash = _safe_text(card_input_hash)
        mode = _safe_text(card_mode)
        card_id = _safe_text(card.id)
        for _ in range(_CAS_MERGE_LIMIT):
            with Session(self.engine) as session:
                self._prepare(session)
                try:
                    saved, created = self._publish_once(
                        session,
                        record_id=record_id,
                        owner_id=safe_owner,
                        card=card.model_copy(update={"id": card_id}),
                        evidence=evidence,
                        published_collection=collection,
                        embedding_fingerprint=fingerprint,
                        candidate_collection=candidate_name,
                        publish_output_hash=output_hash,
                        card_input_hash=input_hash,
                        card_mode=mode,
                    )
                except _RevisionMoved:
                    continue
                try:
                    if created and before_commit is not None:
                        before_commit(session)
                    session.commit()
                except Exception:
                    session.rollback()
                    raise
                return saved
        raise RepoIngestConflict("INGEST_STAGE_CONFLICT")

    def save_budget(
        self,
        record_id: str,
        owner_id: str,
        attempt_id: str,
        expected_revision: int,
        budget: dict,
        *,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        """Persist one grant. A stale revision raises; it is not merged."""
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        payload = _budget_payload(budget)
        safe_owner = _safe_text(owner_id)
        safe_attempt = _safe_text(attempt_id)

        def _write(db: Session) -> RepoIngestRecord:
            now = _as_utc(self._now())
            statement = (
                update(RepoIngestRecordTable)
                .where(RepoIngestRecordTable.id == record_id)
                .where(RepoIngestRecordTable.revision_counter == expected_revision)
                .where(RepoIngestRecordTable.attempt_id == safe_attempt)
                .where(self._lease_matches(safe_owner, now))
                .values(
                    revision_counter=RepoIngestRecordTable.revision_counter + 1,
                    updated_at=now,
                    budget=payload,
                )
            )
            result = db.exec(statement)
            if result.rowcount != 1:
                raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
            db.expire_all()
            row = db.get(RepoIngestRecordTable, record_id)
            if row is None:
                raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
            return _to_record(row)

        return self._run(session, _write)

    def save_metric_summary(
        self,
        record_id: str,
        owner_id: str,
        attempt_id: str,
        expected_revision: int,
        metric_summary: dict,
        *,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        """Persist one run summary. A stale revision raises; it is not merged."""
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        payload = _metric_payload(metric_summary)
        safe_owner = _safe_text(owner_id)
        safe_attempt = _safe_text(attempt_id)

        def _write(db: Session) -> RepoIngestRecord:
            now = _as_utc(self._now())
            row = db.get(RepoIngestRecordTable, record_id)
            if row is None:
                raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
            if (
                row.task_id != payload["task_id"]
                or row.canonical_source_uri != payload["canonical_source_uri"]
                or row.plan_version != payload["plan_version"]
            ):
                raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
            statement = (
                update(RepoIngestRecordTable)
                .where(RepoIngestRecordTable.id == record_id)
                .where(RepoIngestRecordTable.revision_counter == expected_revision)
                .where(RepoIngestRecordTable.attempt_id == safe_attempt)
                .where(self._lease_matches(safe_owner, now))
                .values(
                    revision_counter=RepoIngestRecordTable.revision_counter + 1,
                    updated_at=now,
                    metric_summary=payload,
                )
            )
            result = db.exec(statement)
            if result.rowcount != 1:
                raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
            db.expire_all()
            saved = db.get(RepoIngestRecordTable, record_id)
            if saved is None:
                raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
            return _to_record(saved)

        return self._run(session, _write)

    def save_selection(
        self,
        record_id: str,
        owner_id: str,
        attempt_id: str,
        expected_revision: int,
        selection: dict,
        *,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        """Persist one manifest. A stale revision raises; it is not merged."""
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        payload = _selection_payload(selection)
        safe_owner = _safe_text(owner_id)
        safe_attempt = _safe_text(attempt_id)

        def _write(db: Session) -> RepoIngestRecord:
            now = _as_utc(self._now())
            statement = (
                update(RepoIngestRecordTable)
                .where(RepoIngestRecordTable.id == record_id)
                .where(RepoIngestRecordTable.revision_counter == expected_revision)
                .where(RepoIngestRecordTable.attempt_id == safe_attempt)
                .where(self._lease_matches(safe_owner, now))
                .values(
                    revision_counter=RepoIngestRecordTable.revision_counter + 1,
                    updated_at=now,
                    selection=payload,
                )
            )
            result = db.exec(statement)
            if result.rowcount != 1:
                raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
            db.expire_all()
            row = db.get(RepoIngestRecordTable, record_id)
            if row is None:
                raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
            return _to_record(row)

        return self._run(session, _write)

    def mark_index_verified(
        self,
        record_id: str,
        owner_id: str,
        attempt_id: str,
        expected_revision: int,
        *,
        collection_name: str,
        manifest_hash: str,
        embedding_fingerprint: str,
        session: Session | None = None,
    ) -> RepoIngestRecord:
        """Record a candidate that already passed the id and count check."""
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        if (
            not isinstance(manifest_hash, str)
            or len(manifest_hash) != 64
            or any(ch not in "0123456789abcdef" for ch in manifest_hash)
        ):
            raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
        safe_owner = _safe_text(owner_id)
        safe_attempt = _safe_text(attempt_id)
        safe_collection = _safe_text(collection_name)
        safe_fingerprint = _safe_text(embedding_fingerprint)

        def _write(db: Session) -> RepoIngestRecord:
            now = _as_utc(self._now())
            row = db.get(RepoIngestRecordTable, record_id)
            if row is None:
                raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
            stages = row.stages
            if isinstance(stages, str):
                try:
                    stages = json.loads(stages)
                except ValueError:
                    stages = None
            if not isinstance(stages, dict):
                stages = _empty_stages()
            stages = json.loads(json.dumps(stages))
            index = stages.get("index")
            if not isinstance(index, dict):
                index = {}
            now_text = now.isoformat()
            index.update(
                {
                    "status": "completed",
                    "output_hash": manifest_hash,
                    "manifest_hash": manifest_hash,
                    "candidate_collection": safe_collection,
                    "verified": True,
                    "attempt": safe_attempt,
                    "completed_at": now_text,
                    "updated_at": now_text,
                }
            )
            stages["index"] = index
            statement = (
                update(RepoIngestRecordTable)
                .where(RepoIngestRecordTable.id == record_id)
                .where(RepoIngestRecordTable.revision_counter == expected_revision)
                .where(RepoIngestRecordTable.attempt_id == safe_attempt)
                .where(self._lease_matches(safe_owner, now))
                .values(
                    revision_counter=RepoIngestRecordTable.revision_counter + 1,
                    updated_at=now,
                    stages=stages,
                    candidate_collection=safe_collection,
                    embedding_fingerprint=safe_fingerprint,
                )
            )
            result = db.exec(statement)
            if result.rowcount != 1:
                raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
            db.expire_all()
            saved = db.get(RepoIngestRecordTable, record_id)
            if saved is None:
                raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
            return _to_record(saved)

        return self._run(session, _write)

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
        annotations: Mapping[str, str] | None = None,
    ) -> RepoIngestRecord:
        now_text = _as_utc(self._now()).isoformat()
        stage_fields: dict[str, object] = {
            "status": "running",
            "input_hash": input_hash,
            "attempt": attempt_id,
            "started_at": now_text,
            "updated_at": now_text,
        }
        stage_fields.update(annotations or {})
        return self._write_stage(
            session,
            record_id=record_id,
            stage=stage,
            owner_id=owner_id,
            attempt_id=attempt_id,
            expected_revision=None,
            attempt_must_match=False,
            stage_fields=stage_fields,
            column_values={"owner_id": owner_id, "attempt_id": attempt_id},
        )

    def _publish_once(
        self,
        session: Session,
        *,
        record_id: str,
        owner_id: str,
        card: RepoCard,
        evidence: list[EvidenceItem],
        published_collection: str,
        embedding_fingerprint: str,
        candidate_collection: str,
        publish_output_hash: str,
        card_input_hash: str,
        card_mode: str,
    ) -> tuple[RepoCard, bool]:
        row = session.get(RepoIngestRecordTable, record_id)
        if row is None:
            raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
        stages = row.stages
        if isinstance(stages, str):
            stages = json.loads(stages)
        publish_stage = (stages or {}).get("publish") or {}
        if (
            row.card_id
            and row.published_collection
            and publish_stage.get("input_hash") == card_input_hash
            and publish_stage.get("card_mode") == card_mode
        ):
            existing = session.get(RepoCardTable, row.card_id)
            if existing is None:
                raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
            return _card_from_row(existing), False
        if not isinstance(row.attempt_id, str) or not row.attempt_id:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        attempt_id = _safe_text(row.attempt_id)
        saved = self._bind_evidence_and_card(session, card, evidence)
        expected = row.revision_counter
        now = _as_utc(self._now())
        now_text = now.isoformat()
        pairs: list[object] = [
            "$.card.status",
            "completed",
            "$.card.updated_at",
            now_text,
            "$.publish.status",
            "completed",
            "$.publish.output_hash",
            publish_output_hash,
            "$.publish.attempt",
            attempt_id,
            "$.publish.completed_at",
            now_text,
            "$.publish.updated_at",
            now_text,
            "$.publish.input_hash",
            card_input_hash,
            "$.publish.card_mode",
            card_mode,
        ]
        statement = (
            update(RepoIngestRecordTable)
            .where(RepoIngestRecordTable.id == record_id)
            .where(RepoIngestRecordTable.revision_counter == expected)
            .where(RepoIngestRecordTable.attempt_id == attempt_id)
            .where(self._lease_matches(owner_id, now))
            .values(
                revision_counter=RepoIngestRecordTable.revision_counter + 1,
                updated_at=now,
                card_id=saved.id,
                published_collection=published_collection,
                candidate_collection=candidate_collection,
                embedding_fingerprint=embedding_fingerprint,
                stages=func.json_set(RepoIngestRecordTable.stages, *pairs),
            )
        )
        result = session.exec(statement)
        if result.rowcount == 1:
            session.flush()
            return saved, True
        session.rollback()
        session.expire_all()
        fresh = session.get(RepoIngestRecordTable, record_id)
        if fresh is None or fresh.revision_counter == expected:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        raise _RevisionMoved()

    def _bind_evidence_and_card(
        self,
        session: Session,
        card: RepoCard,
        evidence: list[EvidenceItem],
    ) -> RepoCard:
        evidence_ids: list[str] = []
        for item in evidence:
            found = _find_evidence(session, item.task_id, item.source_uri, item.locator)
            if found is None:
                data = item.model_dump(mode="json")
                used = list(data.get("used_by") or [])
                if card.id not in used:
                    used.append(card.id)
                data["used_by"] = used
                data["id"] = item.id
                session.add(
                    EvidenceTable(
                        id=item.id,
                        task_id=item.task_id,
                        source_uri=item.source_uri,
                        locator=item.locator,
                        evidence_data=data,
                    )
                )
                evidence_ids.append(item.id)
                continue
            data = dict(found.evidence_data or {})
            used = list(data.get("used_by") or [])
            if card.id not in used:
                used.append(card.id)
            data["used_by"] = used
            found.evidence_data = data
            flag_modified(found, "evidence_data")
            session.add(found)
            evidence_ids.append(found.id)
        saved = card.model_copy(update={"evidence_ids": evidence_ids})
        session.add(
            RepoCardTable(
                id=saved.id,
                task_id=saved.task_id,
                repo_url=saved.repo_url,
                card_data=saved.model_dump(mode="json"),
            )
        )
        return saved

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
