"""Quality gates for ingest acceptance. They do not invent a speedup."""

from __future__ import annotations

import json

import pytest

from mo_api.services.repo_ingest_acceptance import (
    AcceptanceError,
    check_cache_accounting,
    check_must_have,
    check_repo_results,
    check_source_uri,
    phase_wall_time,
)


def test_dropped_must_have_fails():
    with pytest.raises(AcceptanceError) as caught:
        check_must_have({"README.md"}, {"README.md", "LICENSE"})
    assert caught.value.code == "MUST_HAVE_MISSING"


def test_swallowed_repo_fails():
    with pytest.raises(AcceptanceError):
        check_repo_results({"https://github.com/o/a", "https://github.com/o/b"}, {"https://github.com/o/a"})


def test_wrong_source_uri_fails():
    with pytest.raises(AcceptanceError):
        check_source_uri("https://github.com/o/a", "https://github.com/o/b")


def test_failure_is_not_a_cache_hit():
    with pytest.raises(AcceptanceError):
        check_cache_accounting(requested=4, hit=4, computed=0, failed=1)


def test_phase_wall_is_not_the_sum_of_concurrent_stages():
    assert phase_wall_time([300.0, 300.0], 300.0) == 300.0


def test_cache_total_must_conserve_when_nothing_failed():
    with pytest.raises(AcceptanceError) as caught:
        check_cache_accounting(requested=4, hit=1, computed=1, failed=0)
    assert caught.value.code == "CACHE_ACCOUNTING"


def test_cache_events_reject_unverified_hits_and_overlapping_keys():
    from mo_api.services.repo_ingest_acceptance import check_cache_events

    with pytest.raises(AcceptanceError) as unverified:
        check_cache_events(
            [{"key": "chunk-a", "status": "hit", "cache_read_ok": False}]
        )
    assert unverified.value.code == "CACHE_HIT_UNVERIFIED"

    with pytest.raises(AcceptanceError) as overlap:
        check_cache_events(
            [
                {"key": "chunk-a", "status": "hit", "cache_read_ok": True},
                {"key": "chunk-a", "status": "failed"},
            ]
        )
    assert overlap.value.code == "CACHE_KEY_OVERLAP"

    with pytest.raises(AcceptanceError) as bad_status:
        check_cache_events([{"key": "chunk-a", "status": "cached"}])
    assert bad_status.value.code == "CACHE_KEY_STATUS"


def test_variant_names_keep_legacy_and_v2_paths():
    module = _load_benchmark_module()
    assert module._path_kind("full-serial") == "legacy"
    assert module._path_kind("tiered-serial") == "legacy"
    assert module._path_kind("full-pipeline") == "v2"
    assert module._path_kind("tiered-pipeline") == "v2"
    assert module._policy_for("full-pipeline") == "full"
    assert module._policy_for("tiered-pipeline") == "tiered"
    assert module._policy_for("tiered-serial") == "tiered"


def test_wall_source_is_the_outer_span_not_the_sum_of_pairs():
    from mo_api.services.repo_ingest_acceptance import check_wall_source

    check_wall_source(120, [(0, 100), (50, 120)])
    with pytest.raises(AcceptanceError) as caught:
        check_wall_source(170, [(0, 100), (50, 120)])
    assert caught.value.code == "WALL_SOURCE"


def _benchmark_script_path():
    from pathlib import Path

    return Path(__file__).resolve().parents[3] / "scripts" / "benchmark_repo_ingest.py"


def _load_benchmark_module():
    import importlib.util

    path = _benchmark_script_path()
    spec = importlib.util.spec_from_file_location(
        "mo_benchmark_repo_ingest_r11", path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _argv(tmp_path, *, scenario, variant, seed=1, repeats=1, name="out.json"):
    return [
        "--dataset",
        "synthetic",
        "--scenario",
        scenario,
        "--variant",
        variant,
        "--repeats",
        str(repeats),
        "--seed",
        str(seed),
        "--output-root",
        str(tmp_path),
        "--output",
        str(tmp_path / name),
    ]


def _read_results(tmp_path):
    import json

    rows = []
    for path in sorted((tmp_path / "_work").glob("*/result.json")):
        rows.append((path, json.loads(path.read_text(encoding="utf-8"))))
    return rows


def _tiny_digest(scenario: str, seed: int, *, drop: set[str] | None = None):
    from dataclasses import replace

    from mo_api.tests.helpers.repo_ingest import SyntheticDigest, load_manifest

    manifest = load_manifest()
    content = {
        path: f"{path}\nfixture line\n" for path in manifest["must_have_paths"]
    }
    for path in drop or ():
        content.pop(path, None)
    return SyntheticDigest(
        scenario=scenario,
        seed=seed,
        content=content,
        tree="\n".join(sorted(content)),
        summary="tiny synthetic",
        source_uri=f"synthetic://{scenario}/{seed}",
        file_hashes={path: "ab" for path in content},
        content_hash="c" * 64,
        file_count=len(content),
        chunk_count=len(content),
        kind_counts={"nl": len(content)},
    )


def _patch_tiny(monkeypatch, module, *, drop: set[str] | None = None):
    def _generate(*, scenario: str, seed: int | None = None):
        return _tiny_digest(scenario, 1 if seed is None else seed, drop=drop)

    monkeypatch.setattr(module, "generate_synthetic_digest", _generate)


def test_full_pipeline_uses_v2_and_full_serial_stays_legacy(
    monkeypatch, tmp_path, capsys
):
    from mo_api.services.repo_ingest_control import ExecutionGuard
    from mo_api.services.repo_ingest_metrics import MetricSink
    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.workflows.nodes import repo_ingest as node

    module = _load_benchmark_module()
    _patch_tiny(monkeypatch, module)
    added: list[str] = []
    seen: list[tuple] = []
    original_add = TaskVectorStore.add_chunks
    original_build = node._build_v2_candidate

    async def _spy_add(self, content, *, source_uri):
        added.append(source_uri)
        return await original_add(self, content, source_uri=source_uri)

    async def _spy_build(*args, **kwargs):
        seen.append((args, kwargs))
        return await original_build(*args, **kwargs)

    monkeypatch.setattr(TaskVectorStore, "add_chunks", _spy_add)
    monkeypatch.setattr(node, "_build_v2_candidate", _spy_build)

    pipeline_rc = module.main(
        _argv(tmp_path, scenario="small", variant="full-pipeline", name="pipe.json")
    )
    pipeline_rows = _read_results(tmp_path)
    assert pipeline_rc == 0
    assert len(pipeline_rows) == 1
    assert pipeline_rows[0][1]["path"] == "v2"
    assert pipeline_rows[0][1]["simulated"] is True
    assert pipeline_rows[0][1]["quality"] == "pass"
    assert pipeline_rows[0][1]["repos"][0]["status"] == "ok"
    assert added == []
    assert seen
    _args, kwargs = seen[0]
    goal = _args[6] if len(_args) > 6 else kwargs["goal"]
    selection = _args[7] if len(_args) > 7 else kwargs["selection"]
    assert isinstance(goal, str) and goal
    assert selection is not None
    assert isinstance(kwargs.get("guard"), ExecutionGuard)
    assert isinstance(kwargs.get("metric_sink"), MetricSink)

    serial_rc = module.main(
        _argv(tmp_path, scenario="small", variant="full-serial", name="serial.json")
    )
    serial = [item for item in _read_results(tmp_path) if item[1]["path"] == "legacy"]
    assert serial_rc == 0
    assert serial
    assert added


def test_two_repeats_keep_distinct_run_files(monkeypatch, tmp_path, capsys):
    module = _load_benchmark_module()
    _patch_tiny(monkeypatch, module)
    first_rc = module.main(
        _argv(tmp_path, scenario="small", variant="full-serial", repeats=2, name="a.json")
    )
    rows = _read_results(tmp_path)
    assert first_rc == 0
    assert len(rows) == 2
    run_ids = [payload["run_id"] for _path, payload in rows]
    assert len(set(run_ids)) == 2
    assert run_ids[0] != run_ids[1]
    preserved = rows[0][0].read_bytes()
    second_rc = module.main(
        _argv(tmp_path, scenario="small", variant="full-serial", repeats=1, name="b.json")
    )
    assert second_rc == 0
    assert rows[0][0].read_bytes() == preserved
    later = _read_results(tmp_path)
    assert len(later) == 3
    assert len({payload["run_id"] for _path, payload in later}) == 3
    summary = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert sorted(run["run_id"] for run in summary["runs"]) == sorted(run_ids)
    assert summary["exit_code"] == 0
    assert len(json.loads((tmp_path / "b.json").read_text(encoding="utf-8"))["runs"]) == 1


def test_held_work_lock_exits_without_writing(monkeypatch, tmp_path, capsys):
    module = _load_benchmark_module()
    lock = module.acquire_work_lock(tmp_path / "_work")
    try:
        rc = module.main(
            _argv(tmp_path, scenario="small", variant="full-serial", name="locked.json")
        )
    finally:
        lock.release()
    captured = capsys.readouterr()
    assert rc != 0
    assert "BENCHMARK_LOCKED" in captured.out + captured.err
    assert list((tmp_path / "_work").glob("*/result.json")) == []


def test_recovery_seed_mismatch_does_not_index(monkeypatch, tmp_path, capsys):
    from mo_api.storage.vector_store import TaskVectorStore

    module = _load_benchmark_module()
    added: list[str] = []
    original_add = TaskVectorStore.add_chunks

    async def _spy_add(self, content, *, source_uri):
        added.append(source_uri)
        return await original_add(self, content, source_uri=source_uri)

    monkeypatch.setattr(TaskVectorStore, "add_chunks", _spy_add)
    module.main(
        _argv(tmp_path, scenario="recovery", variant="full-serial", seed=1, name="r1.json")
    )
    assert added == []
    first = _read_results(tmp_path)
    assert len(first) == 1
    assert first[0][1]["cancelled"] is True
    assert first[0][1]["fingerprint"]["seed"] == 1
    added.clear()
    rc = module.main(
        _argv(tmp_path, scenario="recovery", variant="full-serial", seed=2, name="r2.json")
    )
    captured = capsys.readouterr()
    assert rc != 0
    assert "BENCHMARK_FINGERPRINT" in captured.out + captured.err
    assert added == []


def test_missing_must_have_exits_one_and_keeps_speed(monkeypatch, tmp_path, capsys):
    module = _load_benchmark_module()
    _patch_tiny(monkeypatch, module, drop={"README.md"})
    rc = module.main(
        _argv(tmp_path, scenario="small", variant="full-serial", name="gap.json")
    )
    rows = _read_results(tmp_path)
    assert rc == 1
    assert len(rows) == 1
    payload = rows[0][1]
    assert payload["quality"] != "pass"
    assert payload["quality"] == "MUST_HAVE_MISSING"
    assert "speed" in payload


def test_mixed_five_keeps_four_successes_and_does_not_clone(monkeypatch, tmp_path, capsys):
    module = _load_benchmark_module()
    network: list[str] = []

    def _network(*_args, **_kwargs):
        network.append("clone")
        raise AssertionError("network clone")

    def _card(position, url, _payload, clock):
        clock.advance(10)
        if position == 0:
            error = RuntimeError("card failed")
            error.code = "CARD_FAILED"
            raise error
        return {"repo_url": url}

    monkeypatch.setattr(module, "network_clone", _network)
    monkeypatch.setattr(module, "card_hook", _card)
    monkeypatch.setattr("urllib.request.urlopen", _network)
    rc = module.main(
        _argv(tmp_path, scenario="mixed-5", variant="full-pipeline", name="mix.json")
    )
    rows = _read_results(tmp_path)
    assert rc == 0
    assert len(rows) == 1
    payload = rows[0][1]
    assert payload["path"] == "v2"
    assert payload["simulated"] is True
    repos = payload["repos"]
    assert len(repos) == 5
    assert sum(item["status"] == "ok" for item in repos) == 4
    assert sum(item["status"] == "failed" for item in repos) == 1
    assert network == []
    assert payload["speed"] >= 50


def test_v2_repeat_records_store_cache_keys(monkeypatch, tmp_path, capsys):
    module = _load_benchmark_module()
    _patch_tiny(monkeypatch, module)
    rc = module.main(
        _argv(tmp_path, scenario="small", variant="full-pipeline", name="keys.json")
    )
    payload = _read_results(tmp_path)[0][1]
    events = payload["cache_events"]
    assert rc == 0
    assert payload["quality"] == "pass"
    assert events
    assert all(isinstance(item["key"], str) and len(item["key"]) == 64 for item in events)
    assert all(":hit:" not in item["key"] and not item["key"].endswith(":hit:0") for item in events)


def test_v2_unverified_hit_fails_quality(monkeypatch, tmp_path, capsys):
    from mo_api.storage.vector_store import TaskVectorStore

    module = _load_benchmark_module()
    _patch_tiny(monkeypatch, module)
    original = TaskVectorStore._embed_compute_group

    def _flip_one_hit(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        for event in self.embedding_events:
            if event["status"] == "computed":
                event["status"] = "hit"
                event["cache_read_ok"] = False
                break
        return result

    monkeypatch.setattr(TaskVectorStore, "_embed_compute_group", _flip_one_hit)
    rc = module.main(
        _argv(tmp_path, scenario="small", variant="full-pipeline", name="unverified.json")
    )
    payload = _read_results(tmp_path)[0][1]
    assert rc == 1
    assert payload["quality"] == "CACHE_HIT_UNVERIFIED"
