import pytest

from mo_api.adapters.repo_ingest.gitingest_adapter import (
    GitingestAdapter,
    fit_content_to_budget,
)


def test_under_budget_keeps_everything() -> None:
    content = {"src/a.c": "x" * 10, "docs/b.csv": "y" * 10}
    assert fit_content_to_budget(content, 100) == (content, 0)


def test_over_budget_drops_docs_vendor_data_before_source() -> None:
    content = {
        "src/llama.cpp": "a" * 40,
        "ggml/src/ggml.c": "b" * 40,
        "docs/ops/CPU.csv": "c" * 60,
        "vendor/miniaudio/miniaudio.h": "d" * 30,
        "models/vocab.json": "e" * 5,
        "vllm/model_executor/models/llama.py": "f" * 10,
    }
    kept, dropped = fit_content_to_budget(content, 120)
    assert set(kept) == {
        "src/llama.cpp",
        "ggml/src/ggml.c",
        "vllm/model_executor/models/llama.py",
    }
    assert dropped == 3


def test_over_budget_then_drops_tests_before_core() -> None:
    content = {"src/core.cpp": "a" * 50, "tests/test_big.cpp": "b" * 50, "examples/e.py": "c" * 5}
    kept, _ = fit_content_to_budget(content, 60)
    assert "src/core.cpp" in kept and "tests/test_big.cpp" not in kept


def test_core_alone_over_budget_returns_none() -> None:
    assert fit_content_to_budget({"src/a.c": "a" * 50, "docs/x.md": "b"}, 10) is None


def test_only_low_value_returns_none() -> None:
    assert fit_content_to_budget({"big.txt": "x" * 100}, 10) is None


@pytest.mark.asyncio
async def test_ingest_trims_large_repo_instead_of_failing(monkeypatch) -> None:
    raw = {"src/main.cpp": "int main(){}", "docs/ops/CPU.csv": "x," * 200}

    async def fake_run_ingest(self, repo_url, include_patterns, token=None):
        return ("s", "t", raw)

    monkeypatch.setattr(GitingestAdapter, "_run_ingest", fake_run_ingest)
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter._isolated_worker_enabled",
        lambda: False,
    )
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.get_settings",
        lambda: type(
            "S",
            (),
            {
                "repo_ingest_max_bytes": 100,
                "repo_ingest_exclude_patterns": ".git",
                "repo_ingest_include_patterns": "",
            },
        )(),
    )
    digest = await GitingestAdapter()._ingest_in_process(
        "https://github.com/o/r", clone_timeout_seconds=60
    )
    assert list(digest.content) == ["src/main.cpp"]


def test_dot_dirs_and_nested_tests_drop_before_core() -> None:
    content = {
        "pkg/core.py": "a" * 50,
        ".buildkite/run.sh": "b" * 30,
        "pkg/sub/tests/test_x.py": "c" * 30,
    }
    kept, _ = fit_content_to_budget(content, 60)
    assert list(kept) == ["pkg/core.py"]


def test_minority_top_dir_dropped_but_main_package_kept() -> None:
    content = {"vllm/a.py": "a" * 60, "vllm/b.py": "b" * 30, "rust/x.rs": "r" * 20}
    kept, _ = fit_content_to_budget(content, 95)
    assert set(kept) == {"vllm/a.py", "vllm/b.py"}


def test_main_package_alone_over_budget_returns_none() -> None:
    assert fit_content_to_budget({"vllm/a.py": "a" * 60, "rust/x.rs": "r"}, 50) is None


def test_envelope_fit_leaves_room_for_json_escaping():
    from mo_api.adapters.repo_ingest.gitingest_adapter import (
        ENVELOPE_SLACK_BYTES,
        _serialized_size,
        fit_digest_to_envelope,
    )
    import mo_api.adapters.repo_ingest.gitingest_adapter as ga

    # Code full of quotes/newlines: raw text fits max_bytes, escaped JSON does not.
    line = 'print("x")\n' * 400
    content = {f"pkg/m{i}.py": line for i in range(40)}
    content.update({f"tools/t{i}.py": line for i in range(40)})
    raw = sum(len(v) for v in content.values())
    old = ga.ENVELOPE_SLACK_BYTES
    ga.ENVELOPE_SLACK_BYTES = 0
    try:
        kept, dropped = fit_digest_to_envelope(content, raw)
        assert dropped > 0
        assert _serialized_size(kept, "", "") <= raw
        assert any(k.startswith("pkg/") for k in kept)
    finally:
        ga.ENVELOPE_SLACK_BYTES = old
    assert ENVELOPE_SLACK_BYTES == 2_097_152
