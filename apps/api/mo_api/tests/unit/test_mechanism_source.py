import re

from mo_api.models.mechanism import CodeLocation
from mo_api.models.repo import RepoDigest
from mo_api.models.repo_ingest import RepoHit
from mo_api.services.mechanism.source import (
    excerpt,
    from_digest,
    hit_to_location,
    load_source,
    verify_location,
)
from mo_api.storage.repo_chunking import chunk_text
from mo_api.storage.repo_ingest_repository import RepoIngestRepository


def _digest(files: dict[str, str]) -> RepoDigest:
    return RepoDigest(summary="s", tree="t", content=files, source_uri="https://example.com/repo")


def test_line_of_and_lines():
    text = "alpha\nbeta\ngamma"
    src = from_digest(_digest({"a.py": text}), "ref")
    assert src.line_of("a.py", 0) == 1
    assert src.line_of("a.py", text.index("beta")) == 2
    assert src.line_of("a.py", len(text) - 1) == 3
    assert src.lines("a.py", 1, 3) == ["alpha", "beta", "gamma"]
    assert src.lines("a.py", 0, 99) == ["alpha", "beta", "gamma"]
    assert src.lines("a.py", 2, 2) == ["beta"]
    assert src.line_starts("a.py") is src.line_starts("a.py")


def test_hit_to_location_maps_window():
    text = "".join(f"{index:04d}\n" for index in range(600))
    assert len(text) == 3000
    windows = chunk_text(text)
    document = windows[1]
    src = from_digest(_digest({"lib.py": text}), "ref")
    loc = hit_to_location(
        src,
        RepoHit(document=document, locator="lib.py", source_uri=src.source_uri, distance=0.1),
    )
    assert loc is not None
    start = text.find(document)
    end = start + len(document) - 1
    assert loc.start_line == text.count("\n", 0, start) + 1
    assert loc.end_line == text.count("\n", 0, end) + 1
    assert loc.path == "lib.py"
    assert loc.language == "python"


def test_hit_to_location_missing_returns_none():
    src = from_digest(_digest({"a.py": "alpha\nbeta\n"}), None)
    assert (
        hit_to_location(
            src,
            RepoHit(document="missing", locator="nope.py", source_uri="u", distance=0.2),
        )
        is None
    )
    absent = "zzzz-not-present-" * 20
    assert (
        hit_to_location(
            src,
            RepoHit(document=absent, locator="a.py", source_uri="u", distance=0.2),
        )
        is None
    )


def test_verify_location_symbol():
    text = "class HierarchicalNSW {\nvoid addPoint() {}\n};\n"
    src = from_digest(_digest({"hnswlib/hnswalg.h": text}), "ref")
    present = CodeLocation(
        path="hnswlib/hnswalg.h",
        start_line=2,
        end_line=2,
        symbol="HierarchicalNSW::addPoint",
        language="cpp",
    )
    absent = present.model_copy(update={"start_line": 1, "end_line": 1})
    missing = present.model_copy(update={"path": "missing.h"})
    assert verify_location(src, present, symbol_required=True) is True
    assert verify_location(src, absent, symbol_required=True) is False
    assert verify_location(src, missing, symbol_required=True) is False


def test_excerpt_truncates_with_marker():
    rows = [f"TOKEN{index:02d}-" + ("x" * 60) for index in range(1, 21)]
    text = "\n".join(rows)
    src = from_digest(_digest({"a.py": text}), None)
    loc = CodeLocation(path="a.py", start_line=1, end_line=20, language="python")
    full = excerpt(src, loc, max_chars=10_000)
    assert full.startswith("L1: ")
    assert "TOKEN01-" in full and "TOKEN20-" in full
    assert "中间省略" not in full
    max_chars = 180
    short = excerpt(src, loc, max_chars=max_chars)
    match = re.search(r"  …（中间省略 (\d+) 行）…", short)
    assert match is not None
    head_n = int(max_chars * 0.7)
    tail_n = int(max_chars * 0.3)
    head, tail = short.split(match.group(0), 1)
    assert head == full[:head_n]
    assert tail == full[-tail_n:]
    tail_start = len(full) - tail_n
    expected_omitted = 0
    cursor = 0
    for line in full.split("\n"):
        line_end = cursor + len(line)
        in_head = cursor < head_n
        in_tail = line_end > tail_start
        if not in_head and not in_tail:
            expected_omitted += 1
        cursor = line_end + 1
    assert int(match.group(1)) == expected_omitted
    assert expected_omitted > 0
    assert "TOKEN10-" not in short


def test_load_source_missing_record_returns_none(monkeypatch):
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: object())
    monkeypatch.setattr(
        RepoIngestRepository,
        "list_by_task",
        lambda self, task_id, **kwargs: [],
    )
    assert load_source("task-1", 1, "https://example.com/repo") is None
