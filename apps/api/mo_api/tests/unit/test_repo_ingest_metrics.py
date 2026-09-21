"""T1 repo ingest stage metrics, synthetic fixture, and offline benchmark stub."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlmodel import Session


def _benchmark_script_path() -> Path:
    return Path(__file__).resolve().parents[3] / "scripts" / "benchmark_repo_ingest.py"


def _load_benchmark_module():
    path = _benchmark_script_path()
    spec = importlib.util.spec_from_file_location("mo_benchmark_repo_ingest", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_measure_stage_uses_monotonic_elapsed():
    from mo_api.services.repo_ingest_metrics import measure_stage
    ticks = iter([10.0, 10.125])
    with measure_stage("embed", clock=lambda: next(ticks)) as result:
        pass
    assert result.elapsed_ms == 125.0


def test_measure_stage_records_elapsed_on_exception():
    from mo_api.services.repo_ingest_metrics import (
        clear_recorded_metrics,
        measure_stage,
        recorded_metrics,
    )

    clear_recorded_metrics()
    ticks = iter([5.0, 5.250])
    with pytest.raises(RuntimeError, match="boom"):
        with measure_stage("split", clock=lambda: next(ticks)) as result:
            raise RuntimeError("boom")
    assert result.elapsed_ms == 250.0
    assert result.failed is True
    recorded = recorded_metrics()
    assert len(recorded) == 1
    assert recorded[0].stage == "split"
    assert recorded[0].failed is True
    assert recorded[0].elapsed_ms == 250.0


def test_safe_progress_whitelist_only():
    from mo_api.services.repo_ingest_metrics import safe_progress

    text = safe_progress(1, 3, "index", 10, 20)
    assert "index" in text
    assert "1" in text and "3" in text
    assert "10" in text and "20" in text

    hostile_source = "def leak(): return open('.env').read()  # sk-live-abcdef"
    leaked = safe_progress(
        r"C:\Users\Admin\secret",
        "/Users/foo/.env",
        r"embed; type C:\Users\Admin\.env",
        "sk-live-abcdef012345",
        hostile_source,
    )
    blob = leaked
    assert "\\" not in blob
    assert "C:" not in blob
    assert "/Users" not in blob
    assert ".env" not in blob
    assert "sk-live" not in blob
    assert "def leak" not in blob
    assert "open(" not in blob


@pytest.mark.asyncio
async def test_add_chunks_records_split_and_index_not_embed(tmp_path) -> None:
    from mo_api.services.repo_ingest_metrics import (
        clear_recorded_metrics,
        recorded_metrics,
    )
    from mo_api.storage.vector_store import TaskVectorStore

    clear_recorded_metrics()
    store = TaskVectorStore("t1-add-chunks", persist_dir=str(tmp_path / "chroma"))
    count = await store.add_chunks(
        {
            "README.md": "# demo\n" + ("hello world " * 80),
            "src/main.py": "def main():\n    print('ok')\n" * 40,
        },
        source_uri="https://github.com/o/r",
    )
    assert count >= 2
    stages = [item.stage for item in recorded_metrics()]
    assert "split" in stages
    assert "index" in stages
    assert "embed" not in stages


@pytest.mark.asyncio
async def test_repo_ingest_node_records_ingest_index_and_card(engine, tmp_path) -> None:
    from mo_api.models.repo import RepoCard, RepoDigest
    from mo_api.services.evidence_service import EvidenceService
    from mo_api.services.event_bus import EventBus
    from mo_api.services.repo_ingest_metrics import (
        clear_recorded_metrics,
        recorded_metrics,
    )
    from mo_api.storage.repositories import RepoCardRepository
    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.workflows.execute_context import (
        ExecuteContext,
        clear_context,
        register_context,
    )
    from mo_api.workflows.nodes.repo_ingest import repo_ingest

    task_id = "t1-node-metrics"
    skip_url = "https://github.com/o/already"
    new_url = "https://github.com/o/fresh"

    class FakeAdapter:
        def __init__(self) -> None:
            self.calls: list[str] = []

        async def ingest(self, repo_url: str, *, token: str | None = None):
            self.calls.append(repo_url)
            return RepoDigest(
                summary="summary",
                tree="README.md\nsrc/main.py",
                content={
                    "README.md": "# demo repository\n",
                    "src/main.py": "print('ok')\n",
                    "LICENSE": "MIT License\n",
                },
                source_uri=repo_url,
            )

    class FakeGateway:
        async def complete_recipe(self, recipe_id, messages, **kwargs):
            return (
                '{"project_type":"library","entrypoints":["src/main.py"],"risks":[]}'
            )

    adapter = FakeAdapter()
    existing = RepoCard(
        id="card-existing",
        task_id=task_id,
        repo_url=skip_url,
        repo_name="already",
        summary="already ingested",
    )
    clear_recorded_metrics()
    with Session(engine) as session:
        RepoCardRepository(session).create(existing)
        ctx = ExecuteContext(
            task_id=task_id,
            event_bus=EventBus(),
            evidence_service=EvidenceService(session),
            repo_adapter=adapter,
            paper_adapter=MagicMock(),
            web_adapter=MagicMock(),
            model_gateway=FakeGateway(),
            vector_store_factory=lambda tid: TaskVectorStore(
                tid, persist_dir=str(tmp_path / "chroma")
            ),
            sandbox_runner=MagicMock(),
        )
        ctx.event_bus.publish = AsyncMock(side_effect=ctx.event_bus.publish)
        register_context(task_id, ctx)
        try:
            result = await repo_ingest(
                {
                    "task_id": task_id,
                    "repo_urls": [skip_url, new_url],
                    "permissions": {"allow_repo_clone": True},
                    "repo_cards": [],
                    "evidence_items": [],
                    "ingested_repos": [],
                    "errors": [],
                }
            )
        finally:
            clear_context(task_id)

    assert skip_url in result["ingested_repos"]
    assert new_url in result["ingested_repos"]
    assert adapter.calls == [new_url]
    stages = [item.stage for item in recorded_metrics()]
    assert "ingest" in stages
    assert "card" in stages
    assert "split" in stages or "index" in stages
    assert "embed" not in stages


def test_strict_offline_missing_onnx_cache_does_not_download(monkeypatch, tmp_path, capsys):
    from mo_api.config import Settings

    download_calls: list[str] = []

    def _record_download(*_args, **_kwargs):
        download_calls.append("download")
        raise AssertionError("download helper must not be called")

    monkeypatch.setattr(
        Settings,
        "__init__",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("benchmark must not construct Settings/.env")
        ),
    )
    monkeypatch.setattr(
        "chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2._download",
        _record_download,
        raising=False,
    )
    monkeypatch.setattr(
        "chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2._download_model_if_not_exists",
        _record_download,
        raising=False,
    )

    mod = _load_benchmark_module()
    monkeypatch.setattr(mod, "onnx_minilm_cache_present", lambda cache_dir=None: False)
    rc = mod.main(
        [
            "--dataset",
            "synthetic",
            "--scenario",
            "large",
            "--variant",
            "full-serial",
            "--repeats",
            "5",
            "--strict-offline",
            "--output-root",
            str(tmp_path),
            "--output",
            str(tmp_path / "full-serial.json"),
        ]
    )
    captured = capsys.readouterr()
    blob = captured.out + captured.err
    assert rc != 0
    assert "EMBEDDING_MODEL_CACHE_MISSING" in blob
    assert download_calls == []


def test_benchmark_output_path_escape_exits_nonzero(tmp_path, capsys):
    mod = _load_benchmark_module()
    rc = mod.main(
        [
            "--dataset",
            "synthetic",
            "--scenario",
            "large",
            "--variant",
            "full-serial",
            "--repeats",
            "5",
            "--strict-offline",
            "--output",
            str(tmp_path / "escaped.json"),
        ]
    )
    captured = capsys.readouterr()
    blob = captured.out + captured.err
    assert rc != 0
    assert "OUTPUT_PATH_ESCAPES_ROOT" in blob


def test_synthetic_generator_same_seed_same_hashes():
    from mo_api.tests.helpers.repo_ingest import generate_synthetic_digest

    first = generate_synthetic_digest(scenario="small", seed=20260921)
    second = generate_synthetic_digest(scenario="small", seed=20260921)
    assert first.content_hash == second.content_hash
    assert first.file_hashes == second.file_hashes
    assert first.content == second.content
    assert len(set(first.content.values())) == len(first.content)


def test_manifest_declares_scenarios_and_small_gold_queries():
    from mo_api.tests.helpers.repo_ingest import generate_synthetic_digest, load_manifest

    manifest = load_manifest()
    for name in ("small", "medium", "large", "mixed-5", "recovery"):
        assert name in manifest["scenarios"]
    gold = manifest["gold_queries"]["small"]
    assert len(gold) >= 10
    langs = {item["lang"] for item in gold}
    assert "zh" in langs and "en" in langs
    digest = generate_synthetic_digest(scenario="small", seed=int(manifest["seed"]))
    for path in manifest["must_have_paths"]:
        assert path in digest.content


@pytest.mark.asyncio
async def test_fake_embedding_does_not_construct_onnx_downloader(tmp_path, monkeypatch) -> None:
    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.tests.helpers.repo_ingest import DeterministicFakeEmbeddingFunction

    created = {"onnx": 0, "default": 0}

    def _count_onnx(self, *args, **kwargs):
        created["onnx"] += 1
        raise AssertionError("default ONNX downloader must not be constructed")

    def _count_default(self, *args, **kwargs):
        created["default"] += 1
        raise AssertionError("DefaultEmbeddingFunction must not be constructed")

    monkeypatch.setattr(
        "chromadb.api.types.DefaultEmbeddingFunction.__init__",
        _count_default,
    )
    monkeypatch.setattr(
        "chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2.__init__",
        _count_onnx,
        raising=False,
    )

    store = TaskVectorStore("t1-fake-embed", persist_dir=str(tmp_path / "chroma"))
    assert isinstance(
        getattr(store, "_embedding_function", None),
        DeterministicFakeEmbeddingFunction,
    )
    count = await store.add_chunks(
        {"README.md": "project readme for fake embedding"},
        source_uri="https://github.com/o/r",
    )
    assert count >= 1
    hits = await store.query("project readme", n=1)
    assert hits
    assert created["onnx"] == 0
    assert created["default"] == 0


def test_benchmark_script_does_not_load_dotenv():
    source = _benchmark_script_path().read_text(encoding="utf-8")
    assert "load_dotenv" not in source
    assert "env_file" not in source
    assert "get_settings" not in source
    assert "from mo_api.config import Settings" not in source
    assert "sys.path" in source
