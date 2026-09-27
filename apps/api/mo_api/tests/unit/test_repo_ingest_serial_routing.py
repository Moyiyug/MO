"""Execute routing stays serial: ingest finishes before code understanding runs once."""

from __future__ import annotations

import time
from types import SimpleNamespace

from mo_api.workflows.execute_graph import EXECUTE_EDGES
from mo_api.workflows.nodes.repo_ingest import build_worker_ingest_kwargs


def test_code_understanding_follows_ingest_once() -> None:
    names = [target for _source, target in EXECUTE_EDGES]
    assert names.count("code_understanding") == 1
    ingest_at = names.index("repo_ingest")
    assert names[ingest_at + 1] == "code_understanding"
    assert names.count("repo_ingest") == 1


def test_worker_deadline_uses_the_smaller_clone_budget(monkeypatch, tmp_path) -> None:
    fake = SimpleNamespace(
        chroma_index_dir=str(tmp_path),
        repo_ingest_max_bytes=1000,
        repo_ingest_include_patterns="",
        repo_ingest_exclude_patterns="",
        repo_ingest_worker_timeout_seconds=600,
        repo_ingest_approved_clone_seconds=90,
    )
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: fake,
    )
    before = time.monotonic()
    kwargs = build_worker_ingest_kwargs("task-budget")
    remaining = kwargs["deadline"] - before
    assert 80 < remaining < 95
