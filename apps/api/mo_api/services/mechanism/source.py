"""In-memory source snapshot and line locations for the mechanism explainer.

Pure functions over a loaded digest. ``load_source`` is the only function that
reads the ingest record and snapshot store. It returns None when either is
missing and does not log file contents.
"""
from __future__ import annotations

import logging
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from ...models.mechanism import CodeLocation, Language
from ...models.repo import RepoDigest
from ...models.repo_ingest import RepoHit

logger = logging.getLogger(__name__)

EXT_LANG: dict[str, Language] = {
    ".py": "python",
    ".pyx": "python",
    ".pyi": "python",
    ".h": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".c": "c",
}


def language_of(path: str) -> Language:
    """Map a file path to a mechanism language. ``.h`` is C++."""
    suffix = PurePosixPath(path.replace("\\", "/")).suffix.lower()
    return EXT_LANG.get(suffix, "other")


def _symbol_tail(symbol: str) -> str:
    return symbol.replace("::", ".").split(".")[-1].strip()


@dataclass
class RepoSource:
    source_uri: str
    snapshot_ref: str | None
    files: dict[str, str]
    tree: str = ""
    trimmed_files: int = 0
    _line_starts: dict[str, list[int]] = field(default_factory=dict, repr=False)

    def line_starts(self, path: str) -> list[int]:
        """Byte-free character offsets of each line: ``[0, start of line 2, ...]``."""
        cached = self._line_starts.get(path)
        if cached is not None:
            return cached
        text = self.files.get(path, "")
        starts = [0]
        for index, char in enumerate(text):
            if char == "\n" and index + 1 < len(text):
                starts.append(index + 1)
        self._line_starts[path] = starts
        return starts

    def line_of(self, path: str, offset: int) -> int:
        """1-based line number containing ``offset``."""
        return bisect_right(self.line_starts(path), offset)

    def line_count(self, path: str) -> int:
        text = self.files.get(path)
        if not text:
            return 0
        return len(self.line_starts(path))

    def lines(self, path: str, start: int, end: int) -> list[str]:
        """1-based inclusive line slice. Out-of-range ends are clipped."""
        rows = self.files.get(path, "").splitlines()
        if not rows:
            return []
        start_index = max(1, start)
        end_index = min(len(rows), end)
        if start_index > end_index:
            return []
        return rows[start_index - 1 : end_index]


def from_digest(digest: RepoDigest, snapshot_ref: str | None) -> RepoSource:
    return RepoSource(
        source_uri=digest.source_uri,
        snapshot_ref=snapshot_ref,
        files=dict(digest.content),
        tree=digest.tree,
        trimmed_files=_trimmed(digest.summary),
    )


def _trimmed(summary: str) -> int:
    import re

    match = re.match(r"MO_TRIMMED: kept=\d+ dropped=(\d+)", summary or "")
    return int(match.group(1)) if match else 0


def _has_snapshot(record: object) -> bool:
    ref = getattr(record, "snapshot_ref", None)
    return isinstance(ref, str) and bool(ref.strip())


def load_source(
    task_id: str, plan_version: int | None, canonical_url: str
) -> RepoSource | None:
    """Load one snapshot. Any missing record or snapshot returns None."""
    from ...config import get_settings
    from ...storage.db import get_engine
    from ...storage.repo_ingest_repository import RepoIngestRepository
    from ...storage.repo_snapshot_store import RepoSnapshotError, RepoSnapshotStore

    try:
        records = RepoIngestRepository(get_engine()).list_by_task(task_id)
    except Exception:
        logger.warning("MECHANISM_SNAPSHOT_MISSING task_id=%s", task_id)
        return None
    matched = [
        row
        for row in records
        if getattr(row, "canonical_source_uri", None) == canonical_url and _has_snapshot(row)
    ]
    if plan_version is None:
        if not matched:
            return None
        best = max(int(row.plan_version) for row in matched)
        chosen = [row for row in matched if int(row.plan_version) == best]
    else:
        chosen = [row for row in matched if row.plan_version == plan_version]
    if not chosen:
        return None
    record = chosen[-1]
    try:
        digest = RepoSnapshotStore(get_settings().chroma_index_dir).load(
            task_id, record.snapshot_ref
        )
    except RepoSnapshotError:
        logger.warning("MECHANISM_SNAPSHOT_MISSING task_id=%s", task_id)
        return None
    return from_digest(digest, record.snapshot_ref)


def hit_to_location(src: RepoSource, hit: RepoHit) -> CodeLocation | None:
    """Map a chunk hit back onto the snapshot. Missing text returns None."""
    text = src.files.get(hit.locator)
    if text is None or not hit.document:
        return None
    index = text.find(hit.document)
    matched = len(hit.document)
    if index < 0:
        probe = hit.document[:200]
        index = text.find(probe)
        matched = len(probe)
        if index < 0 or matched <= 0:
            return None
    end_offset = index + matched - 1
    return CodeLocation(
        path=hit.locator,
        start_line=src.line_of(hit.locator, index),
        end_line=src.line_of(hit.locator, end_offset),
        language=language_of(hit.locator),
    )


def verify_location(
    src: RepoSource, loc: CodeLocation, *, symbol_required: bool = False
) -> bool:
    """True when the file exists and the line range is inside it.

    When ``symbol_required`` is set, the last ``::`` or ``.`` segment of
    ``loc.symbol`` must occur in that line range.
    """
    if loc.path not in src.files:
        return False
    count = src.line_count(loc.path)
    if loc.start_line < 1 or loc.end_line > count or loc.end_line < loc.start_line:
        return False
    if not symbol_required:
        return True
    if not loc.symbol:
        return False
    tail = _symbol_tail(loc.symbol)
    if not tail:
        return False
    return tail in "\n".join(src.lines(loc.path, loc.start_line, loc.end_line))


def excerpt(src: RepoSource, loc: CodeLocation, max_chars: int) -> str:
    """Numbered excerpt. Over ``max_chars``, keep 70% head + 30% tail."""
    rows = src.files.get(loc.path, "").splitlines()
    if not rows:
        return ""
    start = max(1, loc.start_line)
    end = min(len(rows), loc.end_line)
    if start > end:
        return ""
    numbered = [f"L{number}: {rows[number - 1]}" for number in range(start, end + 1)]
    full = "\n".join(numbered)
    if max_chars < 0:
        max_chars = 0
    if len(full) <= max_chars:
        return full
    head_n = int(max_chars * 0.7)
    tail_n = int(max_chars * 0.3)
    if head_n + tail_n >= len(full):
        return full
    head = full[:head_n]
    tail = full[-tail_n:] if tail_n else ""
    tail_start = len(full) - tail_n
    omitted = 0
    cursor = 0
    for line in numbered:
        line_end = cursor + len(line)
        in_head = cursor < head_n and line_end > 0
        in_tail = tail_n > 0 and line_end > tail_start and cursor < len(full)
        if not in_head and not in_tail:
            omitted += 1
        cursor = line_end + 1
    marker = f"  …（中间省略 {omitted} 行）…"
    return head + marker + tail


def statement_end_line(text: str, offset: int, *, max_lines: int = 40) -> int:
    """Last line of the call/registration that starts at offset: `.def("add_items",
    &Index::addItems, py::arg(...), ...)` spans several lines, not just the first."""
    start = text.count("\n", 0, offset) + 1
    depth = 0
    seen_open = False
    line = start
    for ch in text[offset:]:
        if ch == "\n":
            line += 1
            if line - start > max_lines:
                return start
        elif ch in "({":
            depth += 1
            seen_open = True
        elif ch in ")}":
            depth -= 1
            if seen_open and depth <= 0:
                return line
    return start
