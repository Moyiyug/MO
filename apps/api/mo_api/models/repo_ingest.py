"""Repo ingest contracts shared by T2–T8 (F-004/F-009).

Frozen dataclasses are computation results. ``RepoIngestRecord`` is the
persistence boundary. Types here do not advance task state.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict

StageName = Literal["ingest", "snapshot", "select", "split", "embed", "index", "card", "publish"]
StageStatus = Literal["pending", "running", "completed", "failed", "needs_review"]
IndexPolicy = Literal["full", "tiered"]

_COMMIT_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_TREE_BRANCH = re.compile(r"/tree/([^/]+)$")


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
    created_at: datetime
    updated_at: datetime


def canonical_source_uri(source_uri: str) -> str:
    """Stable identity key: lowercase host, strip one trailing slash run, keep path case.

    A ``/tree/<branch>`` suffix stays in the path. It is not a commit revision.
    Userinfo is dropped so credentials cannot become part of the key.
    """
    if not isinstance(source_uri, str) or not source_uri.strip():
        raise ValueError("source_uri is required")
    raw = source_uri.strip()
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if not parts.scheme or not host:
        return raw.rstrip("/")
    scheme = parts.scheme.lower()
    port = parts.port
    netloc = host
    if port is not None and not (
        (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    ):
        netloc = f"{host}:{port}"
    return urlunsplit((scheme, netloc, parts.path.rstrip("/"), parts.query, ""))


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
