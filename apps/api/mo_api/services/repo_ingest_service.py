"""Serial repo-card path (F-004/F-009/F-012/R-004).

The model call is persisted as running before it is sent. A result that is
not stored becomes needs_review and is not sent again until
``approve_card_retry``. Static pending labels are used only when selected.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass, replace
from typing import Protocol

from pydantic import ValidationError
from sqlmodel import Session

from ..adapters.model_gateway.gateway import ModelCallError
from ..adapters.model_gateway.profiles import ModelConfigError
from ..adapters.model_gateway.recipes import get_recipe
from ..agents.repo_card import (
    CARD_PROMPT_VERSION,
    CARD_RECIPE_ID,
    CardOutputInvalid,
    RepoCardDraft,
    apply_static_pending,
    apply_stored_card_output,
    card_input_hash,
    draft_to_card,
    infer_repo_card,
    prepare_repo_card,
    validate_card_output,
)
from ..models.repo import RepoCard, RepoDigest
from ..models.repo_ingest import (
    IndexSelection,
    RepoIngestNeedsReview,
    RepoIngestRecord,
    SelectionManifest,
)
from ..storage.repo_ingest_repository import RepoIngestConflict, RepoIngestRepository
from .repo_index_policy import INDEX_POLICY_VERSION, index_policy_version, select_index_content
from ..storage.repositories import ExecutionLeaseRepository
from ..storage.tables import RepoCardTable
from ..storage.vector_store import CandidateIndex, RepoVectorError

logger = logging.getLogger("mo_api.repo_ingest")

DEFAULT_INPUT_CONFIG: dict[str, object] = {
    "policy": "full",
    "policy_version": INDEX_POLICY_VERSION,
    "max_chunks": 5000,
}
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_HEX_64 = re.compile(r"^[0-9a-fA-F]{64}$")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


class _Clock(Protocol):
    def now(self): ...

    def advance(self, *, seconds: int) -> None: ...


class _CardBoundary(Exception):
    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(name)


@dataclass(frozen=True)
class _CardIdentity:
    recipe_id: str
    profile_id: str
    prompt_version: str


def _skip_low_value() -> bool:
    from ..config import get_settings

    return bool(getattr(get_settings(), "repo_index_skip_low_value", False))


def default_input_config(settings: object | None = None) -> dict[str, object]:
    """Code default is full. Settings may select tiered explicitly."""
    resolved = dict(DEFAULT_INPUT_CONFIG)
    if settings is None:
        return resolved
    candidate = getattr(settings, "repo_index_policy", resolved["policy"])
    if candidate in {"full", "tiered"}:
        resolved["policy"] = candidate
    chunks = getattr(settings, "repo_index_max_chunks_per_repo", resolved["max_chunks"])
    if type(chunks) is int and chunks >= 1:
        resolved["max_chunks"] = chunks
    resolved["policy_version"] = index_policy_version(str(resolved["policy"]))
    return resolved


def _resolve_input_config(config: dict | None) -> dict[str, object]:
    if config is None:
        from ..config import get_settings

        return default_input_config(get_settings())
    resolved = dict(config)
    defaults = default_input_config()
    resolved.setdefault("policy", defaults["policy"])
    resolved.setdefault("max_chunks", defaults["max_chunks"])
    if resolved.get("policy") not in {"full", "tiered"}:
        resolved["policy"] = "full"
    max_chunks = resolved.get("max_chunks")
    if type(max_chunks) is not int or max_chunks < 1:
        resolved["max_chunks"] = defaults["max_chunks"]
    resolved["policy_version"] = index_policy_version(str(resolved["policy"]))
    return resolved


def _safe_token(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or "/" in value
        or "\\" in value
        or ".." in value
    ):
        raise ModelConfigError("model profile is not configured")
    return value


def _public_model_code(exc: ModelCallError) -> str:
    code = getattr(exc, "code", None)
    if isinstance(code, str) and _SAFE_CODE.fullmatch(code):
        return code
    return "CARD_RESULT_UNKNOWN"


class RepoIngestService:
    """One repository at a time. Publishing is a short fenced transaction."""

    def __init__(
        self,
        engine,
        *,
        gateway,
        vector_store,
        owner_id: str,
        task_id: str,
        plan_version: int,
        source_uri: str,
        digest: RepoDigest,
        candidate: CandidateIndex,
        config: dict | None = None,
        goal: str = "",
        prompt_version: str | None = None,
        failpoint: str | None = None,
        clock: _Clock | None = None,
        static_fallback: bool = False,
        ttl_seconds: int = 120,
        metric_sink: object | None = None,
    ) -> None:
        self.engine = engine
        self.gateway = gateway
        self.vector_store = vector_store
        self.owner_id = owner_id
        self.task_id = task_id
        self.plan_version = plan_version
        self.source_uri = source_uri
        self.digest = digest
        self.candidate = candidate
        self.goal = goal
        self.config = _resolve_input_config(config)
        self.index_selection: IndexSelection | None = None
        self.prompt_version = prompt_version or CARD_PROMPT_VERSION
        self.failpoint = failpoint
        self.clock = clock
        self.static_fallback = static_fallback
        self.ttl_seconds = ttl_seconds
        self.metric_sink = metric_sink
        self._input_hash = ""
        now = None if clock is None else clock.now
        self.repo = RepoIngestRepository(engine, now=now)

    async def run_serial_card(self) -> RepoCard | None:
        try:
            sink = self.metric_sink
            if sink is None:
                return await self._run_serial_card()
            with sink.measure(
                "card",
                new_work=not sink.stage_finished("card"),
                finished=True,
                persist=False,
            ):
                return await self._run_serial_card()
        except _CardBoundary:
            return None

    async def ingest_snapshot(
        self,
        attempt_dir,
        settings_snapshot: dict,
        deadline: float,
        *,
        snapshot_base,
        client=None,
    ) -> str:
        """Isolated ingest boundary. Does not claim the card stage or call a model."""
        from ..adapters.repo_ingest.worker_client import (
            ISOLATED_WORKER_ENABLED,
            RepoIngestWorkerClient,
            RepoIngestWorkerError,
        )

        if client is None and not ISOLATED_WORKER_ENABLED:
            raise RepoIngestWorkerError("WORKER_DISABLED")
        active = client or RepoIngestWorkerClient(
            task_id=self.task_id,
            snapshot_base=snapshot_base,
        )
        return await active.ingest(
            self.source_uri,
            attempt_dir,
            settings_snapshot,
            deadline,
            extra_env=None,
        )

    def select_index(self, goal: str | None = None, **kwargs) -> IndexSelection:
        """Index view only. The stored digest and the card still see every path."""
        chosen = self.goal if goal is None else goal
        selection = select_index_content(
            self.digest,
            chosen,
            int(self.config["max_chunks"]),
            str(self.config["policy"]),
            **{"skip_low_value": _skip_low_value(), **kwargs},
        )
        self.index_selection = selection
        return selection

    def content_to_index(self, selection: IndexSelection | None = None) -> dict[str, str]:
        chosen = self.index_selection if selection is None else selection
        if chosen is None:
            raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
        return {
            path: self.digest.content[path]
            for path in chosen.selected_paths
            if path in self.digest.content
        }

    def approve_card_retry(self) -> RepoIngestRecord:
        """Allow one new card attempt. Does not call the model."""
        record = self._record()
        attempt = record.attempt_id
        if not isinstance(attempt, str) or not attempt:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        return self.repo.approve_stage_review(
            record.id, "card", self.owner_id, attempt
        )

    def commit_repo_result(
        self,
        record_id: str,
        draft: RepoCardDraft,
        candidate: CandidateIndex,
        owner_id: str,
    ) -> RepoCard:
        """Create the card, bind evidence, and publish in one transaction."""
        self._require_publishable(candidate)
        if not isinstance(draft.card_output, dict):
            raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
        card = draft_to_card(
            draft,
            card_id=uuid.uuid4().hex,
            evidence_ids=[],
        )
        before_commit = self._fail_before_commit if self.failpoint == "failed" else None
        return self.repo.publish_card(
            record_id,
            owner_id,
            card=card,
            evidence=list(draft.candidate_evidence),
            published_collection=candidate.collection_name,
            embedding_fingerprint=candidate.fingerprint,
            candidate_collection=candidate.collection_name,
            publish_output_hash=candidate.chunk_manifest_hash,
            card_input_hash=self._input_hash,
            card_mode=self._card_mode(draft),
            before_commit=before_commit,
        )

    async def _run_serial_card(self) -> RepoCard | None:
        identity = self._identity()
        self._input_hash = card_input_hash(
            self.digest,
            recipe_id=identity.recipe_id,
            profile_id=identity.profile_id,
            prompt_version=identity.prompt_version,
            static_fallback=self.static_fallback,
        )
        record = self.repo.get_or_create(
            self.task_id,
            self.plan_version,
            self.source_uri,
            self.config,
        )
        record = self._reload(record.id)
        self.index_selection = self._selection_for_card(record)
        draft = prepare_repo_card(self.task_id, self.digest)
        if self._already_published(record, identity):
            return self._load_card(record.card_id)
        if self._output_reusable(record, identity):
            draft = apply_stored_card_output(draft, self.digest, record.card_output or {})
        elif self._review_status(record) == "needs_review":
            self._raise_review(record)
        elif self._dispatched_without_output(record):
            self._mark(record, "CARD_RESULT_UNKNOWN")
            raise RepoIngestNeedsReview("CARD_RESULT_UNKNOWN", self.source_uri)
        else:
            draft, record = await self._produce_output(record, draft, identity)
        self._halt("card_output_saved")
        return self._commit_boundary(record, draft)

    async def _produce_output(
        self,
        record: RepoIngestRecord,
        draft: RepoCardDraft,
        identity: _CardIdentity,
    ) -> tuple[RepoCardDraft, RepoIngestRecord]:
        record = self._ensure_running(record, identity)
        if self.static_fallback:
            draft = apply_static_pending(draft, self.digest)
            return draft, self._store_output(record, draft)
        self._halt("before_request")
        attempt = record.attempt_id
        if not isinstance(attempt, str) or not attempt:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        record = self.repo.record_card_dispatch(record.id, self.owner_id, attempt)
        draft = await self._infer_or_review(record, draft)
        record = self._reload(record.id)
        return draft, self._store_output(record, draft)

    async def _infer_or_review(
        self,
        record: RepoIngestRecord,
        draft: RepoCardDraft,
    ) -> RepoCardDraft:
        try:
            inferred = await infer_repo_card(draft, self.digest, self.gateway)
        except CardOutputInvalid:
            self._mark(record, "CARD_OUTPUT_INVALID")
            raise RepoIngestNeedsReview("CARD_OUTPUT_INVALID", self.source_uri) from None
        except ModelCallError as exc:
            code = _public_model_code(exc)
            self._mark(record, code)
            raise RepoIngestNeedsReview(code, self.source_uri) from None
        except Exception:
            self._mark(record, "CARD_RESULT_UNKNOWN")
            raise RepoIngestNeedsReview("CARD_RESULT_UNKNOWN", self.source_uri) from None
        if self.failpoint == "response_unstored":
            self._mark(record, "CARD_RESULT_UNKNOWN")
            raise RepoIngestNeedsReview("CARD_RESULT_UNKNOWN", self.source_uri)
        return inferred

    def _commit_boundary(
        self,
        record: RepoIngestRecord,
        draft: RepoCardDraft,
    ) -> RepoCard | None:
        candidate = self.candidate
        if self.failpoint == "damaged_candidate":
            candidate = replace(candidate, expected_count=candidate.expected_count + 1)
        if self.failpoint == "owner_lost":
            self._steal_lease()
        try:
            return self.commit_repo_result(
                record.id, draft, candidate, self.owner_id
            )
        except RepoIngestConflict:
            if self.failpoint == "owner_lost":
                return None
            raise
        except RepoVectorError:
            if self.failpoint == "damaged_candidate":
                return None
            raise
        except Exception:
            if self.failpoint == "failed":
                self._mark_failed(record)
                return None
            raise

    def _identity(self) -> _CardIdentity:
        recipe = get_recipe(CARD_RECIPE_ID)
        resolver = getattr(self.gateway, "profile_id_for_role", None)
        if callable(resolver):
            profile_id = resolver(recipe.role)
        else:
            resolved = getattr(self.gateway, "resolve_role", None)
            profile = resolved(recipe.role) if callable(resolved) else None
            profile_id = getattr(profile, "id", None)
            if not profile_id:
                store = getattr(self.gateway, "store", None)
                if store is None:
                    raise ModelConfigError("model profile is not configured")
                profile_id = store.profile_for_role(recipe.role).id
        return _CardIdentity(
            recipe_id=_safe_token(CARD_RECIPE_ID),
            profile_id=_safe_token(profile_id),
            prompt_version=_safe_token(self.prompt_version),
        )

    def _ensure_running(
        self,
        record: RepoIngestRecord,
        identity: _CardIdentity,
    ) -> RepoIngestRecord:
        stage = self._card_stage(record)
        same_running = (
            stage.get("status") == "running"
            and stage.get("input_hash") == self._input_hash
            and stage.get("recipe_id") == identity.recipe_id
            and stage.get("profile_id") == identity.profile_id
            and stage.get("prompt_version") == identity.prompt_version
            and stage.get("card_mode") == self._card_mode()
            and str(stage.get("request_dispatched")) != "1"
            and isinstance(record.attempt_id, str)
            and bool(record.attempt_id)
        )
        if same_running:
            return record
        attempt_id = record.attempt_id if isinstance(record.attempt_id, str) else ""
        if not attempt_id:
            attempt_id = uuid.uuid4().hex
        return self.repo.claim_stage(
            record.id,
            "card",
            self.owner_id,
            attempt_id,
            self._input_hash,
            annotations={
                "recipe_id": identity.recipe_id,
                "profile_id": identity.profile_id,
                "prompt_version": identity.prompt_version,
                "card_mode": self._card_mode(),
                "request_dispatched": "0",
            },
        )

    def _store_output(
        self,
        record: RepoIngestRecord,
        draft: RepoCardDraft,
    ) -> RepoIngestRecord:
        output = draft.card_output
        if not isinstance(output, dict):
            raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
        if output.get("static_fallback") is not True:
            output = validate_card_output(output)
        raw = json.dumps(output, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        output_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        attempt = record.attempt_id
        if not isinstance(attempt, str) or not attempt:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        return self.repo.complete_stage(
            record.id,
            "card",
            self.owner_id,
            attempt,
            record.revision_counter,
            {
                "output_hash": output_hash,
                "card_output": output,
                "card_input_hash": self._input_hash,
            },
        )

    def _output_reusable(self, record: RepoIngestRecord, identity: _CardIdentity) -> bool:
        stage = self._card_stage(record)
        output = record.card_output
        if stage.get("input_hash") != self._input_hash:
            return False
        if record.card_input_hash != self._input_hash:
            return False
        if stage.get("recipe_id") != identity.recipe_id:
            return False
        if stage.get("profile_id") != identity.profile_id:
            return False
        if stage.get("prompt_version") != identity.prompt_version:
            return False
        if stage.get("card_mode") != self._card_mode():
            return False
        if not isinstance(output, dict):
            return False
        if stage.get("status") == "needs_review":
            return False
        if stage.get("status") not in {"completed", "running", "failed"}:
            return False
        if output.get("static_fallback") is True:
            return self.static_fallback
        if self.static_fallback:
            return False
        try:
            validate_card_output(output)
        except CardOutputInvalid:
            return False
        return True

    def _already_published(self, record: RepoIngestRecord, identity: _CardIdentity) -> bool:
        if not record.card_id or not record.published_collection:
            return False
        publish = (record.stages or {}).get("publish") or {}
        if publish.get("input_hash") != self._input_hash:
            return False
        return self._output_reusable(record, identity)

    def _dispatched_without_output(self, record: RepoIngestRecord) -> bool:
        stage = self._card_stage(record)
        if stage.get("status") != "running":
            return False
        if str(stage.get("request_dispatched")) != "1":
            return False
        if stage.get("input_hash") != self._input_hash:
            return False
        if record.card_input_hash == self._input_hash and isinstance(record.card_output, dict):
            return False
        return True

    def _review_status(self, record: RepoIngestRecord) -> str | None:
        status = self._card_stage(record).get("status")
        if status == "needs_review":
            return "needs_review"
        return None

    def _raise_review(self, record: RepoIngestRecord) -> None:
        code = record.safe_error_code or "CARD_NEEDS_REVIEW"
        if not isinstance(code, str) or _SAFE_CODE.fullmatch(code) is None:
            code = "CARD_NEEDS_REVIEW"
        raise RepoIngestNeedsReview(code, self.source_uri)

    def _mark(self, record: RepoIngestRecord, code: str) -> None:
        attempt = record.attempt_id
        if not isinstance(attempt, str) or not attempt:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        logger.warning("card inference needs review code=%s", code)
        self.repo.mark_needs_review(record.id, "card", self.owner_id, attempt, code)

    def _mark_failed(self, record: RepoIngestRecord) -> None:
        fresh = self._reload(record.id)
        attempt = fresh.attempt_id
        if not isinstance(attempt, str) or not attempt:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        self.repo.mark_stage_failed(
            fresh.id, "card", self.owner_id, attempt, "CARD_COMMIT_FAILED"
        )

    def _require_publishable(self, candidate: CandidateIndex) -> None:
        if candidate.expected_count != candidate.actual_count or candidate.actual_count < 0:
            raise RepoVectorError("CANDIDATE_DAMAGED")
        if not isinstance(candidate.collection_name, str) or _SAFE_NAME.fullmatch(
            candidate.collection_name
        ) is None:
            raise RepoVectorError("CANDIDATE_DAMAGED")
        if _HEX_64.fullmatch(candidate.chunk_manifest_hash or "") is None:
            raise RepoVectorError("CANDIDATE_DAMAGED")
        if _HEX_64.fullmatch(candidate.fingerprint or "") is None:
            raise RepoVectorError("CANDIDATE_DAMAGED")
        if self._collection_count(candidate.collection_name) != candidate.actual_count:
            raise RepoVectorError("CANDIDATE_DAMAGED")

    def _collection_count(self, name: str) -> int:
        store = self.vector_store
        if store is None:
            raise RepoVectorError("CANDIDATE_DAMAGED")
        try:
            client = store._v2_client_open(create=False)
            collection = client.get_collection(name, embedding_function=None)
            return int(collection.count())
        except RepoVectorError:
            raise
        except Exception:
            raise RepoVectorError("CANDIDATE_DAMAGED") from None

    def _steal_lease(self) -> None:
        if self.clock is None:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        self.clock.advance(seconds=self.ttl_seconds + 1)
        with Session(self.engine) as session:
            ExecutionLeaseRepository(session, now=self.clock.now).acquire(
                self.task_id,
                "owner-lost",
                ttl_seconds=self.ttl_seconds,
            )

    def _fail_before_commit(self, _session: Session) -> None:
        raise RuntimeError("CARD_COMMIT_FAILED")

    def _halt(self, name: str) -> None:
        if self.failpoint == name:
            raise _CardBoundary(name)

    def _selection_for_card(self, record: RepoIngestRecord) -> IndexSelection:
        """Use a stored manifest only when its policy version matches."""
        raw = record.selection
        policy_name = str(self.config.get("policy") or "full")
        version_ok = (
            isinstance(raw, dict)
            and raw.get("schema_version") == 1
            and raw.get("policy_version") == index_policy_version(policy_name)
        )
        if version_ok:
            try:
                manifest = SelectionManifest.model_validate(raw)
            except ValidationError:
                raise RepoIngestConflict("INGEST_OUTPUT_INVALID") from None
            return IndexSelection(
                selected_paths=tuple(manifest.selected_paths),
                deferred_paths=tuple(manifest.deferred_paths),
                reasons=dict(manifest.reasons),
                estimated_chunks=int(manifest.stats.estimated_chunks),
                requires_full=False,
            )
        return select_index_content(
            self.digest,
            self.goal,
            int(self.config["max_chunks"]),
            str(self.config["policy"]),
            skip_low_value=_skip_low_value(),
        )

    def _record(self) -> RepoIngestRecord:
        from ..models.repo_ingest import canonical_source_uri

        wanted = canonical_source_uri(self.source_uri)
        for row in self.repo.list_by_task(self.task_id):
            if row.plan_version == self.plan_version and row.canonical_source_uri == wanted:
                return row
        raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")

    def _reload(self, record_id: str) -> RepoIngestRecord:
        for row in self.repo.list_by_task(self.task_id):
            if row.id == record_id:
                return row
        raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")

    def _load_card(self, card_id: str | None) -> RepoCard:
        if not card_id:
            raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
        with Session(self.engine) as session:
            row = session.get(RepoCardTable, card_id)
        if row is None:
            raise RepoIngestConflict("INGEST_RECORD_NOT_FOUND")
        data = dict(row.card_data or {})
        data.setdefault("id", row.id)
        data.setdefault("task_id", row.task_id)
        data.setdefault("repo_url", row.repo_url)
        return RepoCard.model_validate(data)

    def _card_mode(self, draft: RepoCardDraft | None = None) -> str:
        """Static and model runs must not share a publish identity."""
        if draft is not None:
            output = draft.card_output or {}
            if (output.get("static_fallback") is True) != self.static_fallback:
                raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
        return "static" if self.static_fallback else "model"

    @staticmethod
    def _card_stage(record: RepoIngestRecord) -> dict:
        stage = (record.stages or {}).get("card") or {}
        return stage if isinstance(stage, dict) else {}
