"""chunker-v1 windows and repo-scoped chunk ids (F-004/F-005).

Ids are ``sha256`` of a stable JSON list. The locator is metadata only and is
never used as a filesystem path.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping

from ..models.repo_ingest import RepoChunk, RepoIdentity, canonical_source_uri

CHUNKER_VERSION = "chunker-v1"
CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200


def chunk_text(
    text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP
) -> list[str]:
    if not text:
        return []
    if overlap >= size:
        overlap = size // 2
    step = size - overlap
    chunks: list[str] = []
    index = 0
    while index < len(text):
        chunks.append(text[index : index + size])
        if index + size >= len(text):
            break
        index += step
    return chunks


def content_hash(document: str) -> str:
    return hashlib.sha256(document.encode("utf-8")).hexdigest()


def content_digest_hash(content: Mapping[str, str]) -> str:
    """sha256 of the sorted content JSON. Chunk ids use this digest, not the snapshot ref."""
    raw = json.dumps(content, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def chunk_id(
    canonical: str,
    digest_hash: str,
    locator: str,
    ordinal: int,
    chunk_content_hash: str,
) -> str:
    raw = json.dumps(
        [canonical, digest_hash, locator, ordinal, CHUNKER_VERSION, chunk_content_hash],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def iter_chunks(
    identity: RepoIdentity, content: Mapping[str, str]
) -> Iterator[RepoChunk]:
    canonical = canonical_source_uri(identity.source_uri)
    for locator, text in content.items():
        for ordinal, document in enumerate(chunk_text(text)):
            digest = content_hash(document)
            yield RepoChunk(
                id=chunk_id(canonical, identity.digest_hash, locator, ordinal, digest),
                source_uri=canonical,
                locator=locator,
                ordinal=ordinal,
                document=document,
                content_hash=digest,
            )
