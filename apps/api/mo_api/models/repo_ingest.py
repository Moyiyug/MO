"""Repo ingest contracts shared by T2–T8 (F-004/F-009).

Frozen dataclasses are computation results. ``RepoIngestRecord`` is the
persistence boundary. Types here do not advance task state.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

StageName = Literal["ingest", "snapshot", "select", "split", "embed", "index", "card", "publish"]

_STAGE_SEQUENCE = (
    "ingest",
    "snapshot",
    "select",
    "split",
    "embed",
    "index",
    "card",
    "publish",
)


def visible_ingest_stages(stages: dict) -> dict[str, dict[str, str]]:
    """Explain pending rows that a later recorded output already covers.

    The stored stage dict is not rewritten. A pending row is not marked completed.
    """
    stored = stages or {}

    def _done(name: str) -> bool:
        row = stored.get(name) or {}
        return row.get("status") == "completed" and bool(
            row.get("output_hash") or row.get("completed_at")
        )

    later = next((name for name in reversed(_STAGE_SEQUENCE) if _done(name)), None)
    view: dict[str, dict[str, str]] = {}
    later_index = _STAGE_SEQUENCE.index(later) if later is not None else -1
    for index, name in enumerate(_STAGE_SEQUENCE):
        row = stored.get(name) or {}
        status = str(row.get("status") or "pending")
        if status == "completed":
            view[name] = {"status": "completed", "record": "own"}
        elif status == "pending" and index < later_index:
            view[name] = {"status": "folded", "record": "absent", "covered_by": later or ""}
        else:
            view[name] = {"status": status, "record": "stored"}
    return view
StageStatus = Literal["pending", "running", "completed", "failed", "needs_review"]
IndexPolicy = Literal["full", "tiered"]

_COMMIT_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_TREE_BRANCH = re.compile(r"/tree/([^/]+)$")
_CREDENTIAL_QUERY_KEY = re.compile(
    r"(token|secret|password|passwd|credential|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|^key$|^auth$|^code$|^sig$|^signature$)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RepoIdentity:
    task_id: str
    plan_version: int
    source_uri: str
    digest_hash: str
    revision: str | None  # never treat branch name as commit


@dataclass(frozen=True)
class RepoChunk:
    id: str
    source_uri: str
    locator: str
    ordinal: int
    document: str
    content_hash: str


@dataclass(frozen=True)
class IndexSelection:
    selected_paths: tuple[str, ...]
    deferred_paths: tuple[str, ...]
    reasons: dict[str, str]
    estimated_chunks: int
    requires_full: bool


_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _require_hex64(value: object) -> str:
    if not isinstance(value, str) or _HEX64.fullmatch(value) is None:
        raise ValueError("hash")
    return value


def goal_hash(goal: str) -> str:
    """sha256 of the goal string. An empty goal is a real hash, not a missing value."""
    text = goal if isinstance(goal, str) else ""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def selection_manifest_hash(payload: dict) -> str:
    """sha256 of the canonical SelectionManifest JSON."""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class SelectionStats(BaseModel):
    model_config = ConfigDict(extra="ignore")

    selected_files: int
    deferred_files: int
    estimated_chunks: int


class SelectionManifest(BaseModel):
    """One stored index decision for a task, plan, and canonical repo."""

    model_config = ConfigDict(extra="ignore")

    schema_version: int = 1
    snapshot_ref: str
    canonical_source_uri: str
    plan_version: int
    goal_hash: str
    config_hash: str
    policy_version: str
    chunker_version: str
    embedding_fingerprint: str | None = None
    selected_paths: list[str]
    deferred_paths: list[str]
    reasons: dict[str, str]
    stats: SelectionStats

    @field_validator("schema_version")
    @classmethod
    def _schema_version(cls, value: int) -> int:
        if value != 1:
            raise ValueError("schema_version")
        return value

    @field_validator("plan_version")
    @classmethod
    def _plan_version(cls, value: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("plan_version")
        return value

    @field_validator("snapshot_ref", "goal_hash", "config_hash")
    @classmethod
    def _hex_fields(cls, value: str) -> str:
        return _require_hex64(value)

    @field_validator("embedding_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _require_hex64(value)

    @field_validator("policy_version", "chunker_version", "canonical_source_uri")
    @classmethod
    def _required_text(cls, value: str) -> str:
        if not isinstance(value, str) or not value:
            raise ValueError("text")
        return value


@dataclass(frozen=True)
class RepoHit:
    document: str
    locator: str
    source_uri: str
    distance: float


@dataclass(frozen=True)
class StageMetric:
    stage: StageName
    elapsed_ms: float
    input_bytes: int = 0
    chunks: int = 0
    cache_hits: int = 0


class RepoIngestNeedsReview(RuntimeError):
    def __init__(self, code: str, repo_url: str) -> None:
        self.code, self.repo_url = code, repo_url
        self.needs_review = True
        super().__init__(code)


class RepoIngestRecord(BaseModel):
    """Persisted ingest manifest. Large source bytes stay in the snapshot store."""

    model_config = ConfigDict(extra="ignore")

    id: str
    task_id: str
    plan_version: int
    source_uri: str
    canonical_source_uri: str
    input_config: dict
    config_hash: str
    digest_hash: str | None = None
    snapshot_ref: str | None = None
    selection: dict | None = None
    embedding_fingerprint: str | None = None
    stages: dict
    metric_summary: dict | None = None
    candidate_collection: str | None = None
    published_collection: str | None = None
    card_id: str | None = None
    card_output: dict | None = None
    card_input_hash: str | None = None
    owner_id: str | None = None
    attempt_id: str | None = None
    revision_counter: int = 0
    revision: str | None = None
    safe_error_code: str | None = None
    budget: dict | None = None
    created_at: datetime
    updated_at: datetime


class BudgetApproval(BaseModel):
    """One bounded top-up. The same approval_id must not add quota twice."""

    model_config = ConfigDict(extra="ignore")

    approval_id: str
    chunks_added: int = 0
    seconds_added: float = 0.0
    task_id: str
    plan_version: int
    canonical_source_uri: str
    attempt_id: str


class BudgetResumeTarget(BaseModel):
    """The repo named by one expansion interrupt, saved before that resume is consumed."""

    model_config = ConfigDict(extra="ignore")

    approval_id: str
    canonical_source_uri: str
    attempt_id: str
    shortfall_chunks: int = 0
    shortfall_seconds: float = 0.0


class BudgetGrant(BaseModel):
    """Per-repo compute grant. Base limits plus approvals for this attempt only."""

    model_config = ConfigDict(extra="ignore")

    schema_version: int = 1
    task_id: str
    plan_version: int
    canonical_source_uri: str
    attempt_id: str
    approved_seconds: float
    seconds_per_chunk: float
    max_chunks: int
    elapsed_seconds: float = 0.0
    reserved_chunks: int = 0
    approvals: list[BudgetApproval] = Field(default_factory=list)
    resume_target: BudgetResumeTarget | None = None

    def extra_seconds(self) -> float:
        return float(sum(item.seconds_added for item in self.approvals))

    def extra_chunks(self) -> int:
        return int(sum(item.chunks_added for item in self.approvals))

    def second_limit(self) -> float:
        return float(self.approved_seconds) + self.extra_seconds()

    def chunk_limit(self) -> int:
        return int(self.max_chunks) + self.extra_chunks()

    def covers(self, count: int) -> bool:
        if count <= 0:
            return True
        if self.reserved_chunks + count > self.chunk_limit():
            return False
        remaining = self.second_limit() - float(self.elapsed_seconds)
        return count * float(self.seconds_per_chunk) <= remaining

    def cover_shortfall(self, needed_chunks: int) -> tuple[int, float]:
        needed = int(needed_chunks) if needed_chunks > 0 else 0
        chunk_short = needed - (self.chunk_limit() - int(self.reserved_chunks))
        if chunk_short < 0:
            chunk_short = 0
        remaining = self.second_limit() - float(self.elapsed_seconds)
        second_short = needed * float(self.seconds_per_chunk) - remaining
        if second_short < 0:
            second_short = 0.0
        return chunk_short, float(second_short)

    def apply_approval(self, approval: BudgetApproval) -> bool:
        if any(item.approval_id == approval.approval_id for item in self.approvals):
            return False
        if (
            approval.task_id != self.task_id
            or approval.plan_version != self.plan_version
            or approval.canonical_source_uri != self.canonical_source_uri
            or approval.attempt_id != self.attempt_id
        ):
            return False
        self.approvals.append(approval)
        return True

    def reserve_chunks(self, count: int) -> None:
        if count > 0:
            self.reserved_chunks += int(count)

    def add_elapsed(self, seconds: float) -> None:
        if seconds > 0:
            self.elapsed_seconds += float(seconds)


def _reject_credential_query(query: str) -> None:
    if not query:
        return
    for key, _value in parse_qsl(query, keep_blank_values=True):
        if _CREDENTIAL_QUERY_KEY.search(key):
            raise ValueError("credential query is not allowed")


def _strip_git_alias(path: str) -> str:
    """Drop a trailing ``.git`` segment, including ``.git`` immediately before ``/tree/``."""
    lower = path.lower()
    marker = ".git/tree/"
    search_from = 0
    while True:
        index = lower.find(marker, search_from)
        if index == -1:
            break
        path = path[:index] + path[index + 4 :]
        lower = path.lower()
        search_from = index
    if lower.endswith(".git"):
        path = path[:-4]
    return path


def canonical_source_uri(source_uri: str) -> str:
    """Stable GitHub identity: lowercase host, keep path case, one key per repo spelling.

    Strips a trailing slash, a trailing ``.git`` (and ``.git`` before ``/tree/``),
    the query, and the fragment. ``/tree/<branch>`` stays in the path and is not
    a commit. Userinfo is dropped. A credential-bearing query is rejected and
    must not be stored.
    """
    if not isinstance(source_uri, str) or not source_uri.strip():
        raise ValueError("source_uri is required")
    raw = source_uri.strip()
    parts = urlsplit(raw)
    _reject_credential_query(parts.query)
    host = (parts.hostname or "").lower()
    if not parts.scheme or not host:
        return _strip_git_alias(raw.rstrip("/"))
    scheme = parts.scheme.lower()
    port = parts.port
    netloc = host
    if port is not None and not (
        (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    ):
        netloc = f"{host}:{port}"
    path = _strip_git_alias(parts.path.rstrip("/"))
    return urlunsplit((scheme, netloc, path, "", ""))


def resolve_revision(source_uri: str, declared: str | None) -> str | None:
    """Return a 40-hex commit SHA, or None. Branch names are never commits."""
    if declared is None:
        return None
    text = declared.strip()
    if _COMMIT_SHA.fullmatch(text) is None:
        return None
    try:
        canonical = canonical_source_uri(source_uri)
    except ValueError:
        canonical = source_uri
    match = _TREE_BRANCH.search(canonical)
    if match is not None and match.group(1).lower() == text.lower():
        return None
    return text.lower()
