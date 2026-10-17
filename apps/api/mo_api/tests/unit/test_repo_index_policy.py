"""T5 tiered index policy and full-material fallback (F-004/F-005/F-020).

Gold paths in the fixture manifest are hand labels. They are not copied
from ``select_index_content`` output.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mo_api.models.repo import RepoDigest
from mo_api.tests.helpers.repo_ingest import load_manifest

_REQUIRED_CASES = {
    "entrypoint_install",
    "same_name_readmes",
    "no_readme",
    "multilang",
    "deep_source_and_rare",
    "goal_names_paths",
    "directory_goal",
    "repeated_minified",
    "generated_only_representatives",
    "suppressed_only_source",
    "no_representative",
    "mandatory_over_budget",
    "unrecognized_goal",
    "unrecognized_layout",
    "goal_word_rank",
    "directory_coverage",
    "explicit_full",
    "soft_budgets",
}


def _cases() -> list[dict]:
    cases = load_manifest()["index_policy_cases"]
    if not isinstance(cases, list):
        raise AssertionError("index_policy_cases must be a list")
    return cases


def _case(case_id: str) -> dict:
    for case in _cases():
        if case["id"] == case_id:
            return case
    raise AssertionError(f"missing index policy case {case_id}")


def _text_with_chunks(count: int) -> str:
    if count < 1:
        raise ValueError("chunk count must be positive")
    from mo_api.storage.repo_chunking import CHUNK_OVERLAP, CHUNK_SIZE

    length = CHUNK_SIZE + (count - 1) * (CHUNK_SIZE - CHUNK_OVERLAP)
    unit = b"a" * 39 + b"\n"
    raw = unit * ((length // len(unit)) + 1)
    return raw[:length].decode("ascii")


def _digest_from_case(case: dict) -> RepoDigest:
    shared: dict[str, str] = {}
    for group in case.get("shared_text") or []:
        for path in group:
            shared[path] = "shared-value\n"
    chunk_specs = case.get("chunks") or {}
    content: dict[str, str] = {}
    for path in case["paths"]:
        if path in chunk_specs:
            content[path] = _text_with_chunks(int(chunk_specs[path]))
        elif path in shared:
            content[path] = shared[path]
        else:
            content[path] = f"file {path}\n"
    filler = case.get("filler")
    if filler:
        directory = filler["directory"]
        prefix = filler.get("prefix", "f_")
        ext = filler["ext"]
        for index in range(int(filler["count"])):
            path = f"{directory}/{prefix}{index:04d}{ext}"
            content[path] = f"filler {index} {path}\n"
    return RepoDigest(
        summary=case["id"],
        tree="\n".join(sorted(content)),
        content=content,
        source_uri=f"synthetic://index-policy/{case['id']}",
    )


def _select(digest: RepoDigest, case: dict, expectation: dict):
    from mo_api.services.repo_index_policy import select_index_content

    budget = expectation.get("budget") or {}
    return select_index_content(
        digest,
        case["goal"],
        expectation["max_chunks"],
        expectation.get("policy", case.get("policy", "tiered-v1")),
        approved_seconds=budget.get("approved_seconds"),
        seconds_per_chunk=budget.get("seconds_per_chunk"),
        elapsed_seconds=budget.get("elapsed_seconds", 0.0),
    )


def _assert_partition(selection, digest: RepoDigest) -> None:
    selected = set(selection.selected_paths)
    deferred = set(selection.deferred_paths)
    assert not selected & deferred
    assert selected | deferred == set(digest.content)
    assert list(selection.selected_paths) == sorted(selection.selected_paths)
    assert list(selection.deferred_paths) == sorted(selection.deferred_paths)
    assert set(selection.reasons) == deferred
    from mo_api.storage.repo_chunking import chunk_file

    expected = sum(len(chunk_file(path, digest.content[path])) for path in selection.selected_paths)
    assert selection.estimated_chunks == expected


@pytest.fixture
def repo_digest() -> RepoDigest:
    return _digest_from_case(_case("entrypoint_install"))


@pytest.fixture
def ingest_harness(engine, tmp_path):
    from mo_api.tests.helpers.repo_ingest import ingest_harness as build_harness

    return build_harness(engine, tmp_path)


def test_manifest_gold_covers_phenomena_and_verbatim_paths() -> None:
    cases = {case["id"]: case for case in _cases()}
    assert _REQUIRED_CASES <= set(cases)
    entry = cases["entrypoint_install"]
    assert {"README.md", "LICENSE", "pyproject.toml", "src/main.py"} <= set(entry["paths"])
    for case in cases.values():
        paths = set(case["paths"])
        for missing in case.get("absent") or []:
            assert missing not in paths
        for query in case.get("queries") or []:
            assert query["lang"] in {"zh", "en"}
            assert query["must_have"]
            for path in query["must_have"]:
                assert path in paths or path in set(case.get("must_select") or [])
        for expectation in case.get("expectations") or []:
            for path in expectation.get("selected") or []:
                assert path in paths
            for path in (expectation.get("deferred_reasons") or {}):
                assert path in paths


def test_fixture_chunk_expansion_matches_chunker() -> None:
    from mo_api.storage.repo_chunking import chunk_text

    assert len(chunk_text(_text_with_chunks(1))) == 1
    assert len(chunk_text(_text_with_chunks(8))) == 8
    assert len(chunk_text(_text_with_chunks(40))) == 40


def test_policy_keeps_mandatory_files_and_accounts_for_rest(repo_digest):
    from mo_api.services.repo_index_policy import select_index_content
    s = select_index_content(repo_digest, "检查入口与安装方式", 5000, "tiered")
    selected, deferred = set(s.selected_paths), set(s.deferred_paths)
    assert {"README.md", "LICENSE", "pyproject.toml", "src/main.py"} <= selected
    assert not selected & deferred
    assert selected | deferred == set(repo_digest.content)
    assert all(p in s.reasons for p in deferred)


@pytest.mark.parametrize("case_id", [case["id"] for case in _cases()])
def test_hand_labeled_case(case_id: str) -> None:
    case = _case(case_id)
    digest = _digest_from_case(case)
    from mo_api.services.repo_index_policy import (
        IndexExpansionApprovalRequired,
        summarize_selection,
    )

    if not case.get("expectations"):
        assert case.get("must_select")
        return
    for expectation in case["expectations"]:
        if expectation.get("raises"):
            with pytest.raises(IndexExpansionApprovalRequired) as caught:
                _select(digest, case, expectation)
            assert caught.value.code == expectation["raises"]
            assert str(caught.value) == expectation["raises"]
            continue
        selection = _select(digest, case, expectation)
        _assert_partition(selection, digest)
        assert selection.requires_full is expectation["requires_full"]
        if expectation.get("selected_is_all"):
            assert set(selection.selected_paths) == set(digest.content)
            assert selection.deferred_paths == ()
            assert selection.reasons == {}
        if "selected" in expectation:
            assert set(selection.selected_paths) == set(expectation["selected"])
        if "deferred_reasons" in expectation:
            assert selection.reasons == expectation["deferred_reasons"]
        for query in case.get("queries") or []:
            for path in query["must_have"]:
                assert path in selection.selected_paths
    summary_gold = case.get("summary")
    if summary_gold:
        selection = _select(digest, case, case["expectations"][0])
        summary = summarize_selection(digest, selection)
        assert summary["selected_by_category"] == summary_gold["selected_by_category"]
        assert summary["deferred_by_reason"] == summary_gold["deferred_by_reason"]
        assert summary["estimated_chunks"] == selection.estimated_chunks
        assert summary["requires_full"] is selection.requires_full


def test_soft_budgets_2000_5000_and_full() -> None:
    from mo_api.services.repo_index_policy import select_index_content

    case = _case("soft_budgets")
    digest = _digest_from_case(case)
    must = set(case["must_select"])
    assert len(digest.content) == len(case["paths"]) + int(case["filler"]["count"])
    tiered_2000 = select_index_content(digest, case["goal"], 2000, "tiered-v1")
    tiered_5000 = select_index_content(digest, case["goal"], 5000, "tiered-v1")
    full = select_index_content(digest, case["goal"], 2000, "full")
    for selection in (tiered_2000, tiered_5000, full):
        _assert_partition(selection, digest)
        assert must <= set(selection.selected_paths)
        assert selection.requires_full is False
    assert len(tiered_2000.selected_paths) == 2000
    assert tiered_2000.estimated_chunks == 2000
    assert set(tiered_2000.reasons.values()) == {"over_budget"}
    assert set(tiered_2000.selected_paths) < set(tiered_5000.selected_paths)
    assert set(tiered_5000.selected_paths) == set(digest.content)
    assert tiered_5000.deferred_paths == ()
    assert set(full.selected_paths) == set(digest.content)
    assert full.deferred_paths == ()
    assert full.reasons == {}
    for query in case["queries"]:
        for path in query["must_have"]:
            assert path in tiered_2000.selected_paths


def test_unknown_policy_and_missing_rate_do_not_drop_files() -> None:
    from mo_api.services.repo_index_policy import (
        IndexExpansionApprovalRequired,
        select_index_content,
    )

    layout = _digest_from_case(_case("no_readme"))
    unknown = select_index_content(layout, "检查入口与安装方式", 1, "partial")
    _assert_partition(unknown, layout)
    assert unknown.requires_full is True
    assert set(unknown.selected_paths) == set(layout.content)

    blocked = _digest_from_case(_case("no_representative"))
    with pytest.raises(IndexExpansionApprovalRequired) as caught:
        select_index_content(
            blocked,
            "检查入口与安装方式",
            5000,
            "tiered",
            approved_seconds=100,
        )
    assert caught.value.code == "INDEX_EXPANSION_APPROVAL_REQUIRED"


def test_exact_time_bound_allows_full_fallback() -> None:
    from mo_api.services.repo_index_policy import select_index_content

    case = _case("mandatory_over_budget")
    digest = _digest_from_case(case)
    selection = select_index_content(
        digest,
        case["goal"],
        3,
        "tiered",
        approved_seconds=10,
        seconds_per_chunk=1,
        elapsed_seconds=0,
    )
    assert selection.requires_full is True
    assert set(selection.selected_paths) == set(digest.content)
    assert "README.md" in selection.selected_paths


def test_selector_does_not_mutate_digest_or_import_io(repo_digest) -> None:
    from mo_api.services import repo_index_policy as policy

    source = Path(policy.__file__).read_text(encoding="utf-8")
    for banned in ("httpx", "sqlite3", "chromadb", "get_settings", "socket"):
        assert banned not in source
    before = dict(repo_digest.content)
    policy.select_index_content(repo_digest, "检查入口与安装方式", 11, "tiered")
    assert repo_digest.content == before


def test_settings_defaults_and_rejects_bad_index_policy(monkeypatch) -> None:
    from pydantic import ValidationError

    from mo_api.config import Settings

    monkeypatch.delenv("REPO_INDEX_POLICY", raising=False)
    monkeypatch.delenv("REPO_INDEX_MAX_CHUNKS_PER_REPO", raising=False)
    monkeypatch.delenv("REPO_INDEX_APPROVED_SECONDS", raising=False)
    monkeypatch.delenv("REPO_INDEX_SECONDS_PER_CHUNK", raising=False)
    settings = Settings(_env_file=None)
    assert settings.repo_index_policy == "full"
    assert settings.repo_index_max_chunks_per_repo == 5000
    assert settings.repo_index_approved_seconds == 180
    assert settings.repo_index_seconds_per_chunk == 0.05
    with pytest.raises(ValidationError):
        Settings(_env_file=None, repo_index_policy="remote")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, repo_index_max_chunks_per_repo=0)
    allowed = Settings(
        _env_file=None,
        repo_index_policy="tiered",
        repo_index_max_chunks_per_repo=2000,
    )
    assert allowed.repo_index_policy == "tiered"
    assert allowed.repo_index_max_chunks_per_repo == 2000


def test_env_example_documents_full_default_and_tiered_experiment() -> None:
    root = Path(__file__).resolve().parents[5]
    text = (root / ".env.example").read_text(encoding="utf-8")
    assert "REPO_INDEX_POLICY=full" in text
    assert "REPO_INDEX_MAX_CHUNKS_PER_REPO=5000" in text
    assert "REPO_INDEX_APPROVED_SECONDS=180" in text
    assert "REPO_INDEX_SECONDS_PER_CHUNK=0.05" in text
    assert "tiered" in text
    assert "REPO_INGEST_MAX_INFLIGHT=1" in text


def test_policy_version_is_part_of_config_hash(engine) -> None:
    from mo_api.services.repo_index_policy import INDEX_POLICY_VERSION
    from mo_api.services.repo_ingest_service import default_input_config
    from mo_api.storage.repo_ingest_repository import (
        RepoIngestConflict,
        RepoIngestRepository,
    )

    repo = RepoIngestRepository(engine)
    base = default_input_config()
    assert base["policy"] == "full"
    assert base["policy_version"] == INDEX_POLICY_VERSION
    assert base["max_chunks"] == 5000
    repo.get_or_create("t-policy", 1, "https://github.com/o/r", base)
    changed = dict(base)
    changed["policy_version"] = "index-policy-v0"
    with pytest.raises(RepoIngestConflict) as version_changed:
        repo.get_or_create("t-policy", 1, "https://github.com/o/r", changed)
    assert version_changed.value.code == "INGEST_CONFIG_CHANGED"
    tiered = dict(base)
    tiered["policy"] = "tiered"
    with pytest.raises(RepoIngestConflict) as policy_changed:
        repo.get_or_create("t-policy", 1, "https://github.com/o/r", tiered)
    assert policy_changed.value.code == "INGEST_CONFIG_CHANGED"


def test_service_tiered_index_keeps_full_digest_for_the_card() -> None:
    from mo_api.agents.repo_card import prepare_repo_card
    from mo_api.services.repo_index_policy import index_policy_version
    from mo_api.services.repo_ingest_service import RepoIngestService

    case = _case("same_name_readmes")
    digest = _digest_from_case(case)
    original = dict(digest.content)
    service = RepoIngestService(
        None,
        gateway=None,
        vector_store=None,
        owner_id="owner-policy",
        task_id="policy-task",
        plan_version=1,
        source_uri=digest.source_uri,
        digest=digest,
        candidate=None,
        config={"policy": "tiered", "max_chunks": 11, "policy_version": "ignore-me"},
        goal=case["goal"],
    )
    assert service.config["policy"] == "tiered"
    assert service.config["max_chunks"] == 11
    assert service.config["policy_version"] == index_policy_version("tiered")
    assert service.config["policy_version"] == "index-policy-v2"
    selection = service.select_index()
    indexed = service.content_to_index(selection)
    assert set(indexed) == set(selection.selected_paths)
    assert set(indexed) < set(service.digest.content)
    assert "data/sample.json" in service.digest.content
    assert "docs/README.md" in indexed
    assert service.digest.content == original
    draft = prepare_repo_card(service.task_id, service.digest)
    assert "LICENSE" in {item.locator for item in draft.candidate_evidence}
    assert "pyproject.toml" in {item.locator for item in draft.candidate_evidence}


@pytest.mark.asyncio
async def test_card_prepare_receives_every_digest_path(ingest_harness, monkeypatch) -> None:
    import mo_api.services.repo_ingest_service as service_module
    from mo_api.agents.repo_card import prepare_repo_card
    from mo_api.services.repo_index_policy import INDEX_POLICY_VERSION

    seen: dict[str, object] = {}
    real = prepare_repo_card

    def spy(task_id, digest):
        seen["paths"] = set(digest.content)
        return real(task_id, digest)

    monkeypatch.setattr(service_module, "prepare_repo_card", spy)
    harness = ingest_harness
    await harness.run_until("before_request")
    assert seen["paths"] == set(harness.digest.content)
    record = harness.current_record()
    assert record.input_config["policy"] == "full"
    assert record.input_config["policy_version"] == INDEX_POLICY_VERSION
    assert record.input_config["max_chunks"] == 5000
    assert harness.service.index_selection is not None
    assert harness.service.index_selection.requires_full is False
    from mo_api.services.repo_index_policy import is_low_value_path

    expected = {
        p for p, t in harness.digest.content.items() if not is_low_value_path(p, t)
    }
    assert set(harness.service.index_selection.selected_paths) == expected
    assert harness.gateway.call_count == 0


def test_manifest_json_is_hand_written_not_a_selector_dump() -> None:
    path = (
        Path(__file__).resolve().parents[1] / "fixtures" / "repo_ingest" / "manifest.json"
    )
    raw = path.read_text(encoding="utf-8")
    parsed = json.loads(raw)
    assert "select_index_content" not in raw
    assert parsed["index_policy_cases"][0]["id"] == "entrypoint_install"


_LARGE_GOAL = "检查入口与安装方式"
_GOLDEN_EXAMPLE = "examples/quickstart.py"
_GOLDEN_TEST = "tests/test_main.py"


@pytest.fixture(scope="module")
def large_synthetic():
    from mo_api.tests.helpers.repo_ingest import generate_synthetic_digest

    return generate_synthetic_digest(scenario="large")


def _digest_from_synthetic(synthetic, content: dict[str, str] | None = None) -> RepoDigest:
    body = synthetic.content if content is None else content
    return RepoDigest(
        summary=synthetic.summary,
        tree="\n".join(sorted(body)),
        content=body,
        source_uri=synthetic.source_uri,
    )


def _mandatory_shape(base: str) -> bool:
    if base.startswith(("readme", "license", "licence")):
        return True
    if base in {"pyproject.toml", "package.json", "go.mod", "cargo.toml", "dockerfile"}:
        return True
    if base.startswith("requirements") and base.endswith(".txt"):
        return True
    if base.startswith("dockerfile"):
        return True
    return False


def _doc_file(path: str) -> bool:
    parts = [part.lower() for part in path.replace("\\", "/").split("/") if part]
    if set(parts[:-1]) & {"doc", "docs", "documentation"}:
        return True
    base = parts[-1] if parts else ""
    return base.endswith((".md", ".rst", ".adoc", ".txt"))


def test_tiered_large_fixture_keeps_examples_tests_and_caps_docs(large_synthetic) -> None:
    from mo_api.services.repo_index_policy import select_index_content, summarize_selection
    from mo_api.storage.repo_chunking import chunk_file

    digest = _digest_from_synthetic(large_synthetic)
    selection = select_index_content(digest, _LARGE_GOAL, 5000, "tiered")
    _assert_partition(selection, digest)
    selected = set(selection.selected_paths)
    assert _GOLDEN_EXAMPLE in selected
    assert _GOLDEN_TEST in selected
    summary = summarize_selection(digest, selection)
    docs = int(summary["selected_by_category"].get("docs", 0))
    assert not (docs == 857 and summary["selected_files"] == 866)
    doc_chunks = 0
    for path in selection.selected_paths:
        base = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if not _doc_file(path) or _mandatory_shape(base):
            continue
        doc_chunks += len(chunk_file(path, digest.content[path]))
    assert doc_chunks <= 0.4 * 5000
    assert selection.requires_full is False


def test_tiered_hidden_names_follow_readme_and_source_omits_goldens(large_synthetic) -> None:
    from mo_api.services import repo_index_policy as policy

    renamed = dict(large_synthetic.content)
    renamed.pop(_GOLDEN_EXAMPLE)
    renamed.pop(_GOLDEN_TEST)
    # Minified bodies have no entry import, so score and path cannot keep them.
    renamed["samples/start_here.py"] = "x" * 2000
    renamed["check/test_flow.py"] = "y" * 2000
    renamed["samples/a_first.py"] = "from src.main import main\ndef first():\n    return 1\n"
    renamed["check/test_a.py"] = "from src.main import main\ndef test_a():\n    return 1\n"
    readme = renamed["README.md"].replace(_GOLDEN_EXAMPLE, "samples/start_here.py")
    if "samples/start_here.py" not in readme:
        readme += "\nSee samples/start_here.py.\n"
    if "check/test_flow.py" not in readme:
        readme += "\nSee check/test_flow.py.\n"
    renamed["README.md"] = readme
    digest = _digest_from_synthetic(large_synthetic, renamed)
    selection = policy.select_index_content(digest, _LARGE_GOAL, 5000, "tiered")
    selected = set(selection.selected_paths)
    assert "samples/start_here.py" in selected
    assert "check/test_flow.py" in selected
    blind = dict(renamed)
    blind["README.md"] = (
        blind["README.md"]
        .replace("samples/start_here.py", "omitted-sample")
        .replace("check/test_flow.py", "omitted-check")
    )
    assert "samples/start_here.py" not in blind["README.md"]
    assert "check/test_flow.py" not in blind["README.md"]
    blind_selected = set(
        policy.select_index_content(
            _digest_from_synthetic(large_synthetic, blind),
            _LARGE_GOAL,
            5000,
            "tiered",
        ).selected_paths
    )
    assert "samples/start_here.py" not in blind_selected
    assert "check/test_flow.py" not in blind_selected
    source = Path(policy.__file__).read_text(encoding="utf-8")
    assert _GOLDEN_EXAMPLE not in source
    assert _GOLDEN_TEST not in source


def test_tiered_v1_large_fixture_still_omits_a_golden_path(large_synthetic) -> None:
    from mo_api.services.repo_index_policy import select_index_content

    digest = _digest_from_synthetic(large_synthetic)
    selection = select_index_content(digest, _LARGE_GOAL, 5000, "tiered-v1")
    selected = set(selection.selected_paths)
    omitted = [path for path in (_GOLDEN_EXAMPLE, _GOLDEN_TEST) if path not in selected]
    assert omitted


def test_generated_only_tree_keeps_one_or_records_generated_only() -> None:
    from mo_api.services.repo_index_policy import select_index_content

    content = {
        "generated/widget.min.js": "function x(){return 1}\n",
        "dist/generated_app.js": "function y(){return 2}\n",
    }
    digest = RepoDigest(
        summary="generated-only",
        tree="\n".join(sorted(content)),
        content=content,
        source_uri="synthetic://generated-only",
    )
    selection = select_index_content(digest, _LARGE_GOAL, 1, "tiered")
    _assert_partition(selection, digest)
    reasons = set(selection.reasons.values())
    assert len(selection.selected_paths) >= 1 or "generated_only" in reasons
    assert len(selection.selected_paths) < len(content) or "generated_only" in reasons


def test_docs_json_is_data_and_does_not_use_the_docs_cap() -> None:
    from mo_api.services.repo_index_policy import select_index_content, summarize_selection

    content = {
        "README.md": "readme\n",
        "LICENSE": "mit\n",
        "pyproject.toml": "[project]\nname='x'\n",
        "src/main.py": "def main():\n    return 0\n",
        "docs/guide.md": "guide\n",
        "docs/sample.json": _text_with_chunks(6),
    }
    digest = RepoDigest(
        summary="docs-json",
        tree="\n".join(sorted(content)),
        content=content,
        source_uri="synthetic://docs-json",
    )
    selection = select_index_content(digest, _LARGE_GOAL, 10, "tiered")
    assert "docs/sample.json" in selection.selected_paths
    summary = summarize_selection(digest, selection)
    assert summary["selected_by_category"].get("data") == 1
    assert summary["selected_by_category"].get("docs", 0) == (
        1 if "docs/guide.md" in selection.selected_paths else 0
    )


def test_entry_bonus_does_not_walk_importers_transitively() -> None:
    from mo_api.services.repo_index_policy import select_index_content

    content = {
        "README.md": "readme\n",
        "src/main.py": "def main():\n    return 1\n",
        "src/a_hop.py": "from src.z_direct import value\n",
        "src/z_direct.py": "from src.main import main\n",
    }
    digest = RepoDigest(
        summary="entry-walk",
        tree="\n".join(sorted(content)),
        content=content,
        source_uri="synthetic://entry-walk",
    )
    selection = select_index_content(digest, _LARGE_GOAL, 3, "tiered")
    selected = set(selection.selected_paths)
    assert "src/z_direct.py" in selected
    assert "src/a_hop.py" not in selected


def test_tiered_config_records_policy_v2_and_full_stays_v1() -> None:
    from types import SimpleNamespace

    from mo_api.services.repo_index_policy import index_policy_version
    from mo_api.services.repo_ingest_service import default_input_config

    assert index_policy_version("full") == "index-policy-v1"
    assert index_policy_version("tiered-v1") == "index-policy-v1"
    assert index_policy_version("tiered") == "index-policy-v2"
    assert default_input_config()["policy_version"] == "index-policy-v1"
    tiered = default_input_config(SimpleNamespace(repo_index_policy="tiered"))
    assert tiered["policy"] == "tiered"
    assert tiered["policy_version"] == "index-policy-v2"


def test_full_without_approved_seconds_returns_every_path() -> None:
    from mo_api.services.repo_index_policy import select_index_content

    content = {
        "README.md": "hello\n",
        "src/main.py": "def main():\n    return 1\n",
    }
    digest = RepoDigest(
        summary="full-open",
        tree="README.md\nsrc/main.py",
        content=content,
        source_uri="synthetic://full-open",
    )
    selection = select_index_content(digest, _LARGE_GOAL, 1, "full")
    assert set(selection.selected_paths) == set(content)
    assert selection.deferred_paths == ()
    assert selection.reasons == {}
