"""chunker-v2: syntax-aware Python chunks, fixed windows elsewhere, repo-scoped ids.

Ids are ``sha256`` of a stable JSON list. The locator is metadata only and is
never used as a filesystem path.
"""

from __future__ import annotations

import ast
import hashlib
import json
from collections.abc import Iterator, Mapping

from ..models.repo_ingest import RepoChunk, RepoIdentity, canonical_source_uri

CHUNKER_VERSION = "chunker-v2"
# MiniLM sees at most 256 tokens (~2.7 chars/token for code; 600 chars keeps ~99% of chunks inside it). Keep every chunk
# inside that window so nothing is silently truncated by the embedder.
CHUNK_SIZE = 600
CHUNK_OVERLAP = 80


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


def _unit_spans(tree: ast.Module, lines: list[str]) -> list[tuple[int, int]]:
    """Line spans (0-based, end exclusive) per top-level statement. Decorators and
    comments between statements attach to the statement that follows."""
    spans: list[tuple[int, int]] = []
    previous_end = 0
    for node in tree.body:
        end = getattr(node, "end_lineno", None) or node.lineno
        spans.append((previous_end, end))
        previous_end = end
    if spans:
        spans[-1] = (spans[-1][0], len(lines))
    return spans


def _split_class(node: ast.ClassDef, lines: list[str]) -> list[str] | None:
    """Split an oversized class: class head, then one piece per method that
    repeats the ``class X:`` line so each piece names its owner."""
    methods = [
        n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    if not methods:
        return None
    header = lines[node.lineno - 1]
    first = min(
        [m.lineno - 1 for m in methods]
        + [d.lineno - 1 for m in methods for d in m.decorator_list]
    )
    pieces = ["".join(lines[node.lineno - 1 : first])]
    cursor = first
    for method in methods:
        end = getattr(method, "end_lineno", None) or method.lineno
        pieces.append(header + "".join(lines[cursor:end]))
        cursor = end
    tail = "".join(lines[cursor : node.end_lineno])
    if tail.strip():
        pieces.append(header + tail)
    return pieces


def chunk_python(text: str, size: int = CHUNK_SIZE) -> list[str] | None:
    """Function/class aligned chunks packed up to ``size`` chars, or None when
    the file does not parse (caller falls back to fixed windows)."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return None
    if not tree.body:
        return None
    lines = text.splitlines(keepends=True)
    units: list[str] = []
    for node, (start, end) in zip(tree.body, _unit_spans(tree, lines), strict=True):
        body = "".join(lines[start:end])
        if len(body) <= size:
            units.append(body)
            continue
        parts = _split_class(node, lines) if isinstance(node, ast.ClassDef) else None
        for part in parts or [body]:
            units.extend([part] if len(part) <= size else chunk_text(part, size))
    packed: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + len(unit) > size:
            packed.append(current)
            current = ""
        current += unit
    if current:
        packed.append(current)
    return packed


def chunk_file(locator: str, text: str) -> list[str]:
    """Chunks for one file. Python is syntax aware; everything else uses windows."""
    if not text:
        return []
    if locator.lower().endswith((".py", ".pyi")):
        chunks = chunk_python(text)
        if chunks:
            return chunks
    return chunk_text(text)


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
        for ordinal, document in enumerate(chunk_file(locator, text)):
            digest = content_hash(document)
            yield RepoChunk(
                id=chunk_id(canonical, identity.digest_hash, locator, ordinal, digest),
                source_uri=canonical,
                locator=locator,
                ordinal=ordinal,
                document=document,
                content_hash=digest,
            )
