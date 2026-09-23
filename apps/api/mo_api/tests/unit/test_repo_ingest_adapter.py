"""GitingestAdapter 单元测试。"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from mo_api.adapters.repo_ingest import GitingestAdapter, RepoIngestError
from mo_api.adapters.repo_ingest.gitingest_adapter import _sanitize_error
from mo_api.models.repo import RepoDigest
from mo_api.storage.repo_snapshot_store import RepoSnapshotStore


@pytest.mark.asyncio
async def test_ingest_maps_to_repo_digest(monkeypatch) -> None:
    async def fake_ingest_async(repo_url: str, **kwargs):
        assert kwargs.get("exclude_patterns")
        return ("summary text", "tree text", {"README.md": "hello"})

    monkeypatch.setitem(
        __import__("sys").modules,
        "gitingest",
        type("M", (), {"ingest_async": staticmethod(fake_ingest_async)})(),
    )

    adapter = GitingestAdapter()
    digest = await adapter.ingest("https://github.com/o/r")

    assert isinstance(digest, RepoDigest)
    assert digest.summary == "summary text"
    assert digest.content["README.md"] == "hello"
    assert digest.source_uri == "https://github.com/o/r"


@pytest.mark.asyncio
async def test_ingest_parses_string_content_blob(monkeypatch) -> None:
    blob = (
        "================================================\n"
        "FILE: README.md\n"
        "================================================\n"
        "hello world\n\n"
        "================================================\n"
        "FILE: src/main.py\n"
        "================================================\n"
        "print('ok')\n"
    )

    async def fake_ingest_async(repo_url: str, **kwargs):
        return ("summary text", "tree text", blob)

    monkeypatch.setitem(
        __import__("sys").modules,
        "gitingest",
        type("M", (), {"ingest_async": staticmethod(fake_ingest_async)})(),
    )

    adapter = GitingestAdapter()
    digest = await adapter.ingest("https://github.com/o/r")

    assert digest.content["README.md"] == "hello world"
    assert "print('ok')" in digest.content["src/main.py"]


@pytest.mark.asyncio
async def test_timeout_does_not_retry_or_use_raw_readme(monkeypatch) -> None:
    """A timeout is one fetch. It does not switch includes or read raw README."""
    calls: list[dict] = []
    raw_calls = {"count": 0}

    async def fake_ingest_async(repo_url: str, **kwargs):
        del repo_url
        calls.append(kwargs)
        raise TimeoutError("Operation timed out after 60 seconds")

    def fake_urlopen(request, timeout: int = 20):
        del request, timeout
        raw_calls["count"] += 1
        raise AssertionError("timeout must not drop to raw README fallback")

    monkeypatch.setitem(
        __import__("sys").modules,
        "gitingest",
        type("M", (), {"ingest_async": staticmethod(fake_ingest_async)})(),
    )
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.urlopen",
        fake_urlopen,
    )
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.get_settings",
        lambda: type(
            "S",
            (),
            {
                "repo_ingest_max_bytes": 50_000_000,
                "repo_ingest_exclude_patterns": ".git",
                "repo_ingest_include_patterns": "",
            },
        )(),
    )

    adapter = GitingestAdapter()
    with pytest.raises(RepoIngestError) as caught:
        await adapter.ingest("https://github.com/o/r")

    assert caught.value.code == "INGEST_TIMEOUT"
    assert str(caught.value) == "INGEST_TIMEOUT"
    assert caught.value.attempts == 1
    assert len(calls) == 1
    assert "include_patterns" not in calls[0]
    assert raw_calls["count"] == 0


@pytest.mark.asyncio
async def test_oversize_after_success_does_not_full_clone_again(monkeypatch) -> None:
    """A MO size limit after a successful read must not start another full clone."""
    calls: list[dict] = []

    async def fake_ingest_async(repo_url: str, **kwargs):
        del repo_url
        calls.append(kwargs)
        return ("s", "t", {"big.txt": "x" * 100})

    monkeypatch.setitem(
        __import__("sys").modules,
        "gitingest",
        type("M", (), {"ingest_async": staticmethod(fake_ingest_async)})(),
    )
    def fail_urlopen(*args, **kwargs):
        del args, kwargs
        raise AssertionError("size limit must not use raw README fallback")

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.urlopen",
        fail_urlopen,
    )
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.get_settings",
        lambda: type(
            "S",
            (),
            {
                "repo_ingest_max_bytes": 10,
                "repo_ingest_exclude_patterns": ".git",
                "repo_ingest_include_patterns": "",
            },
        )(),
    )

    adapter = GitingestAdapter()
    with pytest.raises(RepoIngestError) as caught:
        await adapter.ingest("https://github.com/o/r")

    assert caught.value.code == "INGEST_CONTENT_LIMIT"
    assert str(caught.value) == "INGEST_CONTENT_LIMIT"
    assert caught.value.attempts == 1
    assert len(calls) == 1
    assert "include_patterns" not in calls[0]


@pytest.mark.asyncio
async def test_ingest_rejects_oversized_content(monkeypatch) -> None:
    async def fake_ingest_async(repo_url: str, **kwargs):
        return ("s", "t", {"big.txt": "x" * 100})

    monkeypatch.setitem(
        __import__("sys").modules,
        "gitingest",
        type("M", (), {"ingest_async": staticmethod(fake_ingest_async)})(),
    )
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.get_settings",
        lambda: type(
            "S",
            (),
            {
                "repo_ingest_max_bytes": 10,
                "repo_ingest_exclude_patterns": ".git",
            },
        )(),
    )

    adapter = GitingestAdapter()
    with pytest.raises(RepoIngestError) as caught:
        await adapter.ingest("https://github.com/o/r")

    assert caught.value.code == "INGEST_CONTENT_LIMIT"
    assert str(caught.value) == "INGEST_CONTENT_LIMIT"


@pytest.mark.asyncio
async def test_timeout_with_include_patterns_does_not_start_a_second_ingest(
    monkeypatch,
) -> None:
    calls: list[dict] = []

    async def fake_ingest_async(repo_url: str, **kwargs):
        calls.append(kwargs)
        raise TimeoutError("Operation timed out after 60 seconds")

    monkeypatch.setitem(
        __import__("sys").modules,
        "gitingest",
        type("M", (), {"ingest_async": staticmethod(fake_ingest_async)})(),
    )
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.get_settings",
        lambda: type(
            "S",
            (),
            {
                "repo_ingest_max_bytes": 50_000_000,
                "repo_ingest_exclude_patterns": ".git",
                "repo_ingest_include_patterns": "*.md,*.py,*.json",
            },
        )(),
    )

    adapter = GitingestAdapter()
    with pytest.raises(RepoIngestError) as caught:
        await adapter.ingest("https://github.com/o/r")

    assert caught.value.code == "INGEST_TIMEOUT"
    assert str(caught.value) == "INGEST_TIMEOUT"
    assert len(calls) == 1
    assert calls[0]["include_patterns"] == {"*.md", "*.py", "*.json"}


def test_include_patterns_normalize_dot_extensions(monkeypatch) -> None:
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.get_settings",
        lambda: type(
            "S",
            (),
            {
                "repo_ingest_max_bytes": 50_000_000,
                "repo_ingest_exclude_patterns": ".git",
                "repo_ingest_include_patterns": ".md,.py,*.json",
            },
        )(),
    )
    adapter = GitingestAdapter()
    assert adapter._include_patterns == ["*.md", "*.py", "*.json"]


@pytest.mark.asyncio
async def test_worker_path_does_not_mutate_parent_env(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("GIT_SSL_BACKEND", "schannel")
    before = dict(os.environ)
    digest = RepoDigest(
        summary="summary",
        tree="README.md",
        content={"README.md": "hello"},
        source_uri="https://github.com/o/r",
    )
    ref = RepoSnapshotStore(tmp_path).save("task-a", digest)
    attempt = tmp_path / "task-a" / "repo_ingest" / "attempts" / "adapter"
    attempt.mkdir(parents=True)
    seen: list[str] = []

    async def fail_ingest(*args, **kwargs):
        del args, kwargs
        raise AssertionError("in-process ingest must not run")

    class _Client:
        async def ingest(
            self,
            repo_url,
            attempt_dir,
            settings_snapshot,
            deadline,
            token=None,
            extra_env=None,
        ):
            del attempt_dir, settings_snapshot, deadline, token
            if extra_env is not None:
                raise AssertionError("production ingest passes extra_env=None")
            seen.append(repo_url)
            assert dict(os.environ) == before
            return ref

    monkeypatch.setitem(
        __import__("sys").modules,
        "gitingest",
        type("M", (), {"ingest_async": staticmethod(fail_ingest)})(),
    )
    adapter = GitingestAdapter()
    loaded = await adapter.ingest(
        "https://github.com/o/r",
        attempt_dir=str(attempt),
        settings_snapshot={
            "max_bytes": 50_000_000,
            "include_patterns": ["*.md"],
            "exclude_patterns": [".git"],
        },
        deadline=time.monotonic() + 10,
        task_id="task-a",
        snapshot_base=str(tmp_path),
        worker_client=_Client(),
    )

    assert loaded.model_dump() == digest.model_dump()
    assert seen == ["https://github.com/o/r"]
    assert dict(os.environ) == before
    assert os.environ["GIT_SSL_BACKEND"] == "schannel"


def test_sanitize_error_redacts_basic_auth_header() -> None:
    message = (
        "git -c http.https://github.com/.extraheader=Authorization: Basic "
        "YWJjMTIz checkout failed"
    )
    sanitized = _sanitize_error(message)
    assert "YWJjMTIz" not in sanitized
    assert "Authorization: Basic [REDACTED]" in sanitized


@pytest.mark.asyncio
async def test_ingest_uses_gitingest_before_any_raw_fallback(monkeypatch) -> None:
    calls = {"gitingest": 0, "raw": 0}

    async def fake_ingest_async(repo_url: str, **kwargs):
        calls["gitingest"] += 1
        return ("summary text", "tree text", {"README.md": "from gitingest"})

    def fake_urlopen(request, timeout: int = 20):
        calls["raw"] += 1
        raise AssertionError("raw fallback must not run after successful gitingest")

    monkeypatch.setitem(
        __import__("sys").modules,
        "gitingest",
        type("M", (), {"ingest_async": staticmethod(fake_ingest_async)})(),
    )
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.urlopen",
        fake_urlopen,
    )

    adapter = GitingestAdapter()
    digest = await adapter.ingest("https://github.com/run-llama/llama_index")

    assert digest.content["README.md"] == "from gitingest"
    assert calls == {"gitingest": 1, "raw": 0}


@pytest.mark.asyncio
async def test_ingest_uses_raw_fallback_on_checkout_path_error(monkeypatch) -> None:
    async def fake_ingest_async(repo_url: str, **kwargs):
        raise RuntimeError(
            "fatal: cannot create directory at "
            "'llama-index-integrations/postprocessor/very-long-path'"
        )

    class FakeResponse:
        status = 200

        def __init__(self, text: str) -> None:
            self._text = text

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def read(self, size: int = -1) -> bytes:
            return self._text.encode("utf-8")

    def fake_urlopen(request, timeout: int = 20):
        url = request.full_url
        if url.endswith("/README.md"):
            return FakeResponse("# LlamaIndex\nA framework for RAG applications.")
        if url.endswith("/pyproject.toml"):
            return FakeResponse("[project]\nname = 'llama-index'\n")
        raise RuntimeError("404")

    monkeypatch.setitem(
        __import__("sys").modules,
        "gitingest",
        type("M", (), {"ingest_async": staticmethod(fake_ingest_async)})(),
    )
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.urlopen",
        fake_urlopen,
    )
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.get_settings",
        lambda: type(
            "S",
            (),
            {
                "repo_ingest_max_bytes": 50_000_000,
                "repo_ingest_exclude_patterns": ".git",
                "repo_ingest_include_patterns": "*.md,*.py,*.json",
            },
        )(),
    )

    adapter = GitingestAdapter()
    digest = await adapter.ingest("https://github.com/run-llama/llama_index")

    assert digest.content["README.md"].startswith("# LlamaIndex")
    assert "pyproject.toml" in digest.content
    assert "Raw GitHub fallback ingest" in digest.summary


@pytest.mark.asyncio
async def test_import_error_raises_repo_ingest_error(monkeypatch) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "gitingest":
            raise ImportError("no gitingest")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    adapter = GitingestAdapter()
    with pytest.raises(RepoIngestError) as caught:
        await adapter.ingest("https://github.com/o/r")

    assert caught.value.code == "INGEST_RESULT_UNKNOWN"
    assert str(caught.value) == "INGEST_RESULT_UNKNOWN"
    assert "not installed" not in str(caught.value).lower()
    assert "gitingest" not in str(caught.value).lower()
