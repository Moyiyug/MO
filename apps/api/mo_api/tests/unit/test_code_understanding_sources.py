"""T6：v2 code_understanding 按仓检索、分仓 prompt 和来源归因。"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest
from sqlmodel import Session

from mo_api.models.enums import (
    CODE_INSIGHT_LOCATOR_CORE_MODULE_PREFIX,
    CODE_INSIGHT_LOCATOR_EXECUTION_PATH,
    CODE_INSIGHT_LOCATOR_REPO_SUMMARY,
)
from mo_api.models.repo_ingest import RepoHit, canonical_source_uri
from mo_api.services.evidence_service import EvidenceService
from mo_api.services.event_bus import EventBus
from mo_api.storage.repo_ingest_tables import RepoIngestRecordTable
from mo_api.storage.repositories import ReportSectionSeedRepository
from mo_api.storage.vector_store import RepoVectorError
from mo_api.workflows.execute_context import (
    ExecuteContext,
    clear_context,
    register_context,
)
from mo_api.workflows.nodes.code_understanding import code_understanding

PROMPT_VERSION = "code.understanding.sources.v2"
INSTRUCTIONS = (
    "prompt_version: code.understanding.sources.v2\n"
    "Respond with JSON only. One object per repo section. "
    "Do not copy modules or execution paths across repositories.\n"
    '{"repositories":[{"repo_url":"...","core_modules":["..."],"execution_path":"..."}]}\n'
)
GAP_LOCATOR = "code:understanding_gap"
REPO_A = "https://github.com/o/a"
REPO_B = "https://github.com/o/b"
REPO_C = "https://github.com/o/c"
PATH_A = "alpha main -> run_alpha"
PATH_B = "beta main -> serve_beta"


def _header(goal: str, budget: int | None = None) -> str:
    base = f"{INSTRUCTIONS}Goal: "
    full = f"{base}{goal}\n"
    if budget is None or len(full) <= budget:
        return full
    room = budget - len(base) - 1
    if room < 0:
        return full[:budget]
    return f"{base}{goal[:room]}\n"


def _section(url: str, parts: list[tuple[str, str]]) -> str:
    body = f"## repo {url}\n"
    for locator, snippet in parts:
        body += f"- locator: {locator}\n{snippet}\n"
    return body


def _sections(prompt: str) -> dict[str, str]:
    matches: list[tuple[int, str]] = []
    marker = "\n## repo "
    start = 0
    while True:
        found = prompt.find(marker, start)
        if found < 0:
            break
        line_end = prompt.find("\n", found + 1)
        if line_end < 0:
            line_end = len(prompt)
        url = prompt[found + len(marker) : line_end].strip()
        matches.append((found + 1, url))
        start = line_end
    sections: dict[str, str] = {}
    for index, (offset, url) in enumerate(matches):
        end = matches[index + 1][0] if index + 1 < len(matches) else len(prompt)
        sections[url] = prompt[offset:end]
    return sections


def _hit(url: str, locator: str, document: str) -> RepoHit:
    return RepoHit(document=document, locator=locator, source_uri=url, distance=0.2)


class _Store:
    def __init__(self, plan_version: int | None = None) -> None:
        self.plan_version = plan_version
        self.calls: list[tuple] = []
        self.hits: dict[str, list[RepoHit]] = {}
        self.fail: set[str] = set()
        self.legacy_hits: list[RepoHit] = []

    async def query(self, text: str, n: int = 5) -> list[dict[str, str]]:
        self.calls.append(("query", text, n, self.plan_version))
        return [
            {
                "document": hit.document,
                "locator": hit.locator,
                "source_uri": hit.source_uri,
            }
            for hit in self.legacy_hits[:n]
        ]

    async def query_repo(self, source_uri: str, text: str, n: int = 5) -> list[RepoHit]:
        canonical = canonical_source_uri(source_uri)
        self.calls.append(("query_repo", canonical, text, n, self.plan_version))
        if canonical in self.fail:
            raise RepoVectorError("REPO_INDEX_NOT_PUBLISHED")
        return list(self.hits.get(canonical, []))[:n]


class _Gateway:
    def __init__(self, responder) -> None:
        self.responder = responder
        self.calls: list[tuple[str, str, dict]] = []

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        content = messages[0]["content"]
        self.calls.append((recipe_id, content, dict(kwargs)))
        return self.responder(content)


def _publish(engine, task_id: str, plan_version: int, url: str, *, published: bool) -> None:
    canonical = canonical_source_uri(url)
    now = datetime(2026, 9, 22, tzinfo=timezone.utc)
    with Session(engine) as session:
        session.add(
            RepoIngestRecordTable(
                id=uuid.uuid4().hex,
                task_id=task_id,
                plan_version=plan_version,
                source_uri=canonical,
                canonical_source_uri=canonical,
                input_config={"policy": "full"},
                config_hash="hash",
                stages={},
                published_collection=f"c-{plan_version}-{canonical[-1]}" if published else None,
                card_id="card-present" if not published else None,
                revision_counter=0,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()


def _v2_payload(rows: list[tuple[str, list[str], str]]) -> str:
    return json.dumps(
        {
            "repositories": [
                {
                    "repo_url": url,
                    "core_modules": modules,
                    "execution_path": path,
                }
                for url, modules, path in rows
            ]
        }
    )


def _urls_in_prompt(prompt: str) -> list[str]:
    return list(_sections(prompt))


async def _run(engine, store: _Store, gateway: _Gateway, *, goal: str, ingested: list[str], task_id: str | None = None):
    task_id = task_id or f"t6-{uuid.uuid4().hex}"
    state = {
        "task_id": task_id,
        "goal": goal,
        "repo_urls": list(ingested),
        "ingested_repos": list(ingested),
        "code_insights": [],
        "evidence_items": [],
    }
    with Session(engine) as session:
        register_context(
            task_id,
            ExecuteContext(
                task_id=task_id,
                event_bus=EventBus(),
                evidence_service=EvidenceService(session),
                repo_adapter=object(),
                paper_adapter=object(),
                web_adapter=object(),
                model_gateway=gateway,
                vector_store_factory=lambda _tid: store,
                sandbox_runner=object(),
            ),
        )
        try:
            result = await code_understanding(state)
        finally:
            clear_context(task_id)
    with Session(engine) as session:
        seeds = ReportSectionSeedRepository(session).list_by_task_and_section(
            task_id, "technical_route"
        )
    return result, seeds


def _insights(result, type_name: str | None = None) -> list[dict]:
    rows = list(result["code_insights"])
    if type_name is None:
        return rows
    return [row for row in rows if row.get("type") == type_name]


def _assert_one_understanding_call(gateway: _Gateway) -> str:
    assert [call[0] for call in gateway.calls] == ["code.understanding"]
    assert gateway.calls[0][2] == {}
    return gateway.calls[0][1]


def _long_doc(marker: str, fill: str, tail: str) -> str:
    return f"{marker} " + (fill * 880) + tail


@pytest.mark.asyncio
async def test_two_repos_same_path_are_attributed_separately(engine) -> None:
    doc_a = _long_doc("ALPHA_ONLY_SNIPPET", "A", "TAIL_A_NOT_IN_PROMPT")
    doc_b = _long_doc("BETA_ONLY_SNIPPET", "B", "TAIL_B_NOT_IN_PROMPT")
    task_id = "t6-two-repos"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    store = _Store()
    store.hits[REPO_A] = [
        _hit(REPO_B, "src/main.py", doc_b),
        _hit(REPO_A, "src/main.py", doc_a),
        _hit(REPO_A, "src/a_extra.py", "SECOND_A_SNIPPET"),
        _hit(REPO_A, "src/dropped.py", "THIRD_A_EXCLUDED"),
    ]
    store.hits[REPO_B] = [
        _hit(REPO_A, "src/main.py", doc_a),
        _hit(REPO_B, "src/main.py", doc_b),
        _hit(REPO_B, "src/b_extra.py", "SECOND_B_SNIPPET"),
    ]

    def respond(prompt: str) -> str:
        rows = []
        for url in _urls_in_prompt(prompt):
            path = PATH_A if url == REPO_A else PATH_B
            rows.append((url, ["src/main.py"], path))
        return _v2_payload(rows)

    gateway = _Gateway(respond)
    result, seeds = await _run(
        engine,
        store,
        gateway,
        goal="compare entrypoints",
        ingested=[REPO_B, REPO_A],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    assert len(prompt) <= 6000
    sections = _sections(prompt)
    assert set(sections) == {REPO_A, REPO_B}
    section_a = sections[REPO_A]
    section_b = sections[REPO_B]
    assert REPO_A in section_a
    assert "src/main.py" in section_a
    assert "src/a_extra.py" in section_a
    assert "ALPHA_ONLY_SNIPPET" in section_a
    assert "SECOND_A_SNIPPET" in section_a
    assert "BETA_ONLY_SNIPPET" not in section_a
    assert "TAIL_A_NOT_IN_PROMPT" not in section_a
    assert "THIRD_A_EXCLUDED" not in section_a
    assert "src/b_extra.py" not in section_a
    assert "SECOND_B_SNIPPET" not in section_a
    assert section_a.count("- locator:") == 2
    assert REPO_B in section_b
    assert "src/main.py" in section_b
    assert "BETA_ONLY_SNIPPET" in section_b
    assert "SECOND_B_SNIPPET" in section_b
    assert "ALPHA_ONLY_SNIPPET" not in section_b
    assert "TAIL_B_NOT_IN_PROMPT" not in section_b
    assert "src/a_extra.py" not in section_b
    assert section_b.count("- locator:") == 2
    assert "A" * (800 - len("ALPHA_ONLY_SNIPPET ") + 1) not in prompt
    assert "B" * (800 - len("BETA_ONLY_SNIPPET ") + 1) not in prompt

    repo_calls = [call for call in store.calls if call[0] == "query_repo"]
    assert [call[1] for call in repo_calls] == [REPO_A, REPO_B]
    assert {call[3] for call in repo_calls} == {5}
    assert {call[4] for call in repo_calls} == {1}
    assert store.plan_version == 1
    assert not any(call[0] == "query" for call in store.calls)

    paths = {row["repo_url"]: row["path"] for row in _insights(result, "execution_path")}
    assert paths == {REPO_A: PATH_A, REPO_B: PATH_B}
    modules = {(row["repo_url"], row["module"]) for row in _insights(result, "core_module")}
    assert modules == {(REPO_A, "src/main.py"), (REPO_B, "src/main.py")}
    for row in result["code_insights"]:
        assert row["prompt_version"] == PROMPT_VERSION
        assert row["label"] == "inference"
    summaries = {
        item["source_uri"]: item["quote_or_summary"]
        for item in result["evidence_items"]
        if item["locator"] == CODE_INSIGHT_LOCATOR_REPO_SUMMARY
    }
    assert PATH_A in summaries[REPO_A]
    assert PATH_B not in summaries[REPO_A]
    assert PATH_B in summaries[REPO_B]
    assert PATH_A not in summaries[REPO_B]
    path_evidence = {
        item["source_uri"]: item["quote_or_summary"]
        for item in result["evidence_items"]
        if item["locator"] == CODE_INSIGHT_LOCATOR_EXECUTION_PATH
    }
    assert path_evidence == {REPO_A: PATH_A, REPO_B: PATH_B}
    module_sources = {
        item["source_uri"]
        for item in result["evidence_items"]
        if item["locator"] == f"{CODE_INSIGHT_LOCATOR_CORE_MODULE_PREFIX}src/main.py"
    }
    assert module_sources == {REPO_A, REPO_B}
    assert len(seeds) == 1
    data = seeds[0].structured_data
    assert data["prompt_version"] == PROMPT_VERSION
    assert "primary_repo" not in data
    by_url = {row["repo_url"]: row for row in data["repositories"]}
    assert by_url[REPO_A]["status"] == "analyzed"
    assert by_url[REPO_A]["execution_path"] == PATH_A
    assert by_url[REPO_B]["execution_path"] == PATH_B
    assert by_url[REPO_A]["core_modules"] == ["src/main.py"]
    assert by_url[REPO_B]["core_modules"] == ["src/main.py"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        '{"core_modules":["src/alpha_only.py"],"execution_path":"alpha-only-path"}',
        'notes "core_modules": ["src/alpha_only.py"] "execution_path": "alpha-only-path"',
    ],
)
async def test_bad_v2_payload_does_not_stamp_modules(engine, payload: str) -> None:
    task_id = f"t6-bad-{uuid.uuid4().hex}"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    store = _Store()
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "alpha body")]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "beta body")]
    gateway = _Gateway(lambda _prompt: payload)
    result, seeds = await _run(
        engine,
        store,
        gateway,
        goal="attribute",
        ingested=[REPO_B, REPO_A],
        task_id=task_id,
    )
    _assert_one_understanding_call(gateway)
    blob = json.dumps(result["code_insights"])
    assert "src/alpha_only.py" not in blob
    assert "alpha-only-path" not in blob
    assert _insights(result, "core_module") == []
    assert _insights(result, "execution_path") == []
    assert _insights(result, "repo_summary") == []
    gaps = _insights(result, "gap")
    assert {row["repo_url"] for row in gaps} == {REPO_A, REPO_B}
    assert {row["reason"] for row in gaps} == {"invalid_response"}
    assert {row["label"] for row in gaps} == {"pending"}
    evidence_blob = json.dumps(result["evidence_items"])
    assert "src/alpha_only.py" not in evidence_blob
    assert "alpha-only-path" not in evidence_blob
    assert seeds[0].structured_data["repositories"]
    for row in seeds[0].structured_data["repositories"]:
        assert row["status"] == "gap"
        assert row["reason"] == "invalid_response"
        assert row["core_modules"] == []
        assert row["execution_path"] == ""


@pytest.mark.asyncio
async def test_missing_repo_stays_pending_without_copied_path(engine) -> None:
    task_id = "t6-missing"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    store = _Store()
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "alpha body")]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "beta body")]
    gateway = _Gateway(
        lambda _prompt: _v2_payload([(REPO_A, ["src/main.py"], PATH_A)])
    )
    result, seeds = await _run(
        engine,
        store,
        gateway,
        goal="attribute",
        ingested=[REPO_B, REPO_A],
        task_id=task_id,
    )
    _assert_one_understanding_call(gateway)
    assert {row["path"] for row in _insights(result, "execution_path")} == {PATH_A}
    assert _insights(result, "execution_path")[0]["repo_url"] == REPO_A
    gaps = _insights(result, "gap")
    assert len(gaps) == 1
    assert gaps[0]["repo_url"] == REPO_B
    assert gaps[0]["reason"] == "missing_model_repo"
    assert gaps[0]["label"] == "pending"
    blob = json.dumps([row for row in result["code_insights"] if row["repo_url"] == REPO_B])
    assert PATH_A not in blob
    assert "src/main.py" not in blob
    by_url = {row["repo_url"]: row for row in seeds[0].structured_data["repositories"]}
    assert by_url[REPO_B]["status"] == "gap"
    assert by_url[REPO_B]["execution_path"] == ""
    assert by_url[REPO_A]["status"] == "analyzed"


@pytest.mark.asyncio
async def test_invalid_repo_fields_do_not_borrow_sibling(engine) -> None:
    task_id = "t6-invalid-repo"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    store = _Store()
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "alpha body")]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "beta body")]
    payload = json.dumps(
        {
            "repositories": [
                {
                    "repo_url": REPO_A,
                    "core_modules": ["src/main.py"],
                    "execution_path": PATH_A,
                },
                {
                    "repo_url": REPO_B,
                    "core_modules": ["src/main.py"],
                    "execution_path": 12,
                },
            ]
        }
    )
    result, _seeds = await _run(
        engine,
        store,
        _Gateway(lambda _prompt: payload),
        goal="attribute",
        ingested=[REPO_A, REPO_B],
        task_id=task_id,
    )
    assert [row["repo_url"] for row in _insights(result, "execution_path")] == [REPO_A]
    gap = _insights(result, "gap")
    assert len(gap) == 1
    assert gap[0]["repo_url"] == REPO_B
    assert gap[0]["reason"] == "invalid_repo"
    borrowed = json.dumps([row for row in result["code_insights"] if row["repo_url"] == REPO_B])
    assert PATH_A not in borrowed
    assert "src/main.py" not in borrowed


@pytest.mark.asyncio
async def test_prompt_budget_gap_is_not_analyzed(engine, monkeypatch: pytest.MonkeyPatch) -> None:
    goal = "goal"
    one = _section(REPO_A, [("src/main.py", "A")])
    budget = len(_header(goal)) + len(one)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.code_understanding.PROMPT_CHAR_BUDGET",
        budget,
        raising=False,
    )
    task_id = "t6-budget"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    store = _Store()
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "A" * 40)]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "B" * 40)]
    gateway = _Gateway(
        lambda _prompt: _v2_payload(
            [
                (REPO_A, ["only-a.py"], "path-a"),
                (REPO_B, ["only-b.py"], "path-b"),
            ]
        )
    )
    result, seeds = await _run(
        engine,
        store,
        gateway,
        goal=goal,
        ingested=[REPO_A, REPO_B],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    assert prompt == _header(goal) + one
    assert REPO_B not in prompt
    assert "only-b.py" not in json.dumps(result["code_insights"])
    assert "path-b" not in json.dumps(result["code_insights"])
    assert {row["module"] for row in _insights(result, "core_module")} == {"only-a.py"}
    assert _insights(result, "core_module")[0]["repo_url"] == REPO_A
    gap = _insights(result, "gap")
    assert len(gap) == 1
    assert gap[0]["repo_url"] == REPO_B
    assert gap[0]["reason"] == "prompt_budget"
    assert gap[0]["label"] == "pending"
    quotes = [
        item["quote_or_summary"]
        for item in result["evidence_items"]
        if item["locator"] == GAP_LOCATOR and item["source_uri"] == REPO_B
    ]
    assert quotes == [f"pending prompt_budget {PROMPT_VERSION}"]
    by_url = {row["repo_url"]: row for row in seeds[0].structured_data["repositories"]}
    assert by_url[REPO_B]["status"] == "gap"
    assert by_url[REPO_B]["core_modules"] == []
    assert any("prompt_budget" in warning and REPO_B in warning for warning in seeds[0].warnings)


@pytest.mark.asyncio
async def test_second_snippet_does_not_crowd_out_another_repo(
    engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    goal = "goal"
    minimum_a = _section(REPO_A, [("src/main.py", "A")])
    minimum_b = _section(REPO_B, [("src/main.py", "B")])
    budget = len(_header(goal)) + len(minimum_a) + len(minimum_b)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.code_understanding.PROMPT_CHAR_BUDGET",
        budget,
        raising=False,
    )
    task_id = "t6-no-crowd"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    store = _Store()
    store.hits[REPO_A] = [
        _hit(REPO_A, "src/main.py", "A" * 10),
        _hit(REPO_A, "src/a_extra.py", "Q" * 10),
    ]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "B" * 10)]
    gateway = _Gateway(
        lambda prompt: _v2_payload(
            [
                (url, ["src/main.py"], PATH_A if url == REPO_A else PATH_B)
                for url in _urls_in_prompt(prompt)
            ]
        )
    )
    result, _seeds = await _run(
        engine,
        store,
        gateway,
        goal=goal,
        ingested=[REPO_A, REPO_B],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    assert prompt == _header(goal) + minimum_a + minimum_b
    assert "src/a_extra.py" not in prompt
    assert {row["repo_url"] for row in _insights(result, "execution_path")} == {REPO_A, REPO_B}
    assert _insights(result, "gap") == []


@pytest.mark.asyncio
async def test_remaining_snippet_characters_rotate_across_repos(
    engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    goal = "goal"
    minimum_a = _section(REPO_A, [("src/main.py", "A")])
    minimum_b = _section(REPO_B, [("src/main.py", "B")])
    budget = len(_header(goal)) + len(minimum_a) + len(minimum_b) + 5
    monkeypatch.setattr(
        "mo_api.workflows.nodes.code_understanding.PROMPT_CHAR_BUDGET",
        budget,
        raising=False,
    )
    task_id = "t6-rotate"
    _publish(engine, task_id, 1, REPO_B, published=True)
    _publish(engine, task_id, 1, REPO_A, published=True)
    store = _Store()
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "A" * 50)]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "B" * 50)]
    gateway = _Gateway(lambda _prompt: _v2_payload([]))
    _result, _seeds = await _run(
        engine,
        store,
        gateway,
        goal=goal,
        ingested=[REPO_B, REPO_A],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    expected = (
        _header(goal)
        + _section(REPO_A, [("src/main.py", "A" * 4)])
        + _section(REPO_B, [("src/main.py", "B" * 3)])
    )
    assert prompt == expected
    assert len(prompt) == budget


@pytest.mark.asyncio
async def test_prompt_cuts_two_snippets_while_top10_stays_untrimmed(engine) -> None:
    task_id = "t6-top10"
    _publish(engine, task_id, 1, REPO_A, published=True)
    store = _Store()
    store.hits[REPO_A] = [
        _hit(REPO_A, f"src/file_{index}.py", f"HIT{index:02d}" + ("Z" * 2000))
        for index in range(12)
    ]
    gateway = _Gateway(lambda prompt: _v2_payload([
        (url, ["src/file_0.py"], "path") for url in _urls_in_prompt(prompt)
    ]))
    _result, _seeds = await _run(
        engine,
        store,
        gateway,
        goal="retrieve",
        ingested=[REPO_A],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    assert "HIT00" in prompt
    assert "HIT01" in prompt
    assert "HIT02" not in prompt
    assert "Z" * 801 not in prompt
    assert [call for call in store.calls if call[0] == "query_repo"][0][3] == 5

    async def _untrimmed_top10() -> list[RepoHit]:
        return await store.query_repo(REPO_A, "retrieve", n=10)

    hits = await _untrimmed_top10()
    assert len(hits) == 10
    assert len(hits[0].document) == len("HIT00") + 2000
    assert hits[9].document.startswith("HIT09")
    assert "HIT09" not in prompt
    assert store.calls[-1] == ("query_repo", REPO_A, "retrieve", 10, 1)


@pytest.mark.asyncio
async def test_plan_version_is_taken_from_published_records(engine) -> None:
    """Two published versions and no pin are a pending gap, not a newest-version read."""
    task_id = "t6-ambiguous-plan"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    _publish(engine, task_id, 2, REPO_C, published=True)
    store = _Store()
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "OLDER_A_BODY")]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "OLDER_B_BODY")]
    store.hits[REPO_C] = [_hit(REPO_C, "src/main.py", "NEWER_C_BODY")]
    gateway = _Gateway(
        lambda _prompt: _v2_payload(
            [
                (REPO_C, ["src/newer.py"], "path-newer"),
                (REPO_A, ["src/older.py"], "path-older"),
            ]
        )
    )
    result, seeds = await _run(
        engine,
        store,
        gateway,
        goal="version",
        ingested=[REPO_A, REPO_B, REPO_C],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    assert "## repo " not in prompt
    assert "OLDER_A_BODY" not in prompt
    assert "OLDER_B_BODY" not in prompt
    assert "NEWER_C_BODY" not in prompt
    assert store.calls == []
    assert store.plan_version is None
    gaps = _insights(result, "gap")
    assert [row["repo_url"] for row in gaps] == [REPO_A, REPO_B, REPO_C]
    assert {row["reason"] for row in gaps} == {"ambiguous_plan_version"}
    assert {row["label"] for row in gaps} == {"pending"}
    assert _insights(result, "core_module") == []
    assert _insights(result, "execution_path") == []
    assert _insights(result, "repo_summary") == []
    blob = json.dumps(result["code_insights"])
    assert "src/newer.py" not in blob
    assert "src/older.py" not in blob
    assert "path-newer" not in blob
    assert "path-older" not in blob
    by_url = {row["repo_url"]: row for row in seeds[0].structured_data["repositories"]}
    assert list(by_url) == [REPO_A, REPO_B, REPO_C]
    assert {row["status"] for row in by_url.values()} == {"gap"}
    assert {row["reason"] for row in by_url.values()} == {"ambiguous_plan_version"}
    assert all(row["core_modules"] == [] and row["execution_path"] == "" for row in by_url.values())


@pytest.mark.asyncio
async def test_explicit_plan_version_does_not_read_another_version(engine) -> None:
    task_id = "t6-pinned-plan"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 2, REPO_B, published=True)
    store = _Store(plan_version=1)
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "alpha body")]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "beta body")]
    gateway = _Gateway(
        lambda prompt: _v2_payload(
            [(url, ["src/main.py"], PATH_A) for url in _urls_in_prompt(prompt)]
        )
    )
    result, _seeds = await _run(
        engine,
        store,
        gateway,
        goal="pinned",
        ingested=[REPO_A, REPO_B],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    assert list(_sections(prompt)) == [REPO_A]
    assert [call[1] for call in store.calls if call[0] == "query_repo"] == [REPO_A]
    assert store.plan_version == 1
    assert REPO_B not in prompt
    assert {row["repo_url"] for row in result["code_insights"]} == {REPO_A}


@pytest.mark.asyncio
async def test_missing_pinned_version_keeps_legacy_query(engine) -> None:
    task_id = "t6-no-fallback"
    _publish(engine, task_id, 1, REPO_A, published=True)
    store = _Store(plan_version=9)
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "SHOULD_NOT_ENTER_LEGACY")]
    store.legacy_hits = [_hit(REPO_A, "legacy.py", "LEGACY_HIT")]
    gateway = _Gateway(
        lambda _prompt: '{"core_modules":["legacy.py"], "execution_path":"legacy path"}'
    )
    result, seeds = await _run(
        engine,
        store,
        gateway,
        goal="fallback",
        ingested=[REPO_A, REPO_B],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    assert "## repo " not in prompt
    assert "SHOULD_NOT_ENTER_LEGACY" not in prompt
    assert "LEGACY_HIT" in prompt
    assert [call[0] for call in store.calls] == ["query"]
    assert store.calls[0][2] == 5
    assert store.plan_version == 9
    assert {row["repo_url"] for row in _insights(result, "core_module")} == {REPO_A}
    assert seeds[0].structured_data["primary_repo"] == REPO_A
    summaries = _insights(result, "repo_summary")
    assert {row["repo_url"] for row in summaries} == {REPO_A, REPO_B}


@pytest.mark.asyncio
async def test_unpublished_row_is_not_queried(engine) -> None:
    task_id = "t6-unpublished"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=False)
    store = _Store()
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "alpha body")]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "BETA_UNPUBLISHED")]
    gateway = _Gateway(
        lambda prompt: _v2_payload(
            [(url, ["src/main.py"], PATH_A) for url in _urls_in_prompt(prompt)]
            + [(REPO_B, ["src/stolen.py"], PATH_B)]
        )
    )
    result, _seeds = await _run(
        engine,
        store,
        gateway,
        goal="published only",
        ingested=[REPO_A, REPO_B],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    assert [call[1] for call in store.calls if call[0] == "query_repo"] == [REPO_A]
    assert "BETA_UNPUBLISHED" not in prompt
    assert REPO_B not in prompt
    assert {row["repo_url"] for row in result["code_insights"]} == {REPO_A}
    assert "src/stolen.py" not in json.dumps(result["code_insights"])
    assert PATH_B not in json.dumps(result["code_insights"])


@pytest.mark.asyncio
async def test_index_error_is_a_gap_without_a_second_recipe_call(engine) -> None:
    task_id = "t6-index-error"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    store = _Store()
    store.fail.add(REPO_B)
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "alpha body")]
    gateway = _Gateway(
        lambda prompt: _v2_payload(
            [(url, ["src/main.py"], PATH_A) for url in _urls_in_prompt(prompt)]
        )
    )
    result, _seeds = await _run(
        engine,
        store,
        gateway,
        goal="index",
        ingested=[REPO_A, REPO_B],
        task_id=task_id,
    )
    _assert_one_understanding_call(gateway)
    assert [call[1] for call in store.calls if call[0] == "query_repo"] == [REPO_A, REPO_B]
    gap = _insights(result, "gap")
    assert len(gap) == 1
    assert gap[0]["repo_url"] == REPO_B
    assert gap[0]["reason"] == "index_unavailable"
    assert {row["repo_url"] for row in _insights(result, "execution_path")} == {REPO_A}


@pytest.mark.asyncio
async def test_no_hits_is_a_gap(engine) -> None:
    task_id = "t6-no-hits"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    store = _Store()
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "alpha body")]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "")]
    gateway = _Gateway(
        lambda prompt: _v2_payload(
            [(url, ["src/main.py"], PATH_A) for url in _urls_in_prompt(prompt)]
        )
    )
    result, _seeds = await _run(
        engine,
        store,
        gateway,
        goal="empty",
        ingested=[REPO_A, REPO_B],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    assert REPO_B not in prompt
    gap = _insights(result, "gap")
    assert len(gap) == 1
    assert gap[0]["repo_url"] == REPO_B
    assert gap[0]["reason"] == "no_hits"


@pytest.mark.asyncio
async def test_goal_that_fills_the_budget_does_not_analyze_repos(engine) -> None:
    task_id = "t6-huge-goal"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    store = _Store()
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "alpha body")]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "beta body")]
    gateway = _Gateway(
        lambda _prompt: '{"core_modules":["src/alpha_only.py"],"execution_path":"alpha-only-path"}'
    )
    result, seeds = await _run(
        engine,
        store,
        gateway,
        goal="G" * 20000,
        ingested=[REPO_B, REPO_A],
        task_id=task_id,
    )
    prompt = _assert_one_understanding_call(gateway)
    assert len(prompt) == 6000
    assert prompt.startswith(INSTRUCTIONS)
    assert REPO_A not in prompt
    assert REPO_B not in prompt
    assert "src/alpha_only.py" not in json.dumps(result["code_insights"])
    gaps = _insights(result, "gap")
    assert {row["repo_url"] for row in gaps} == {REPO_A, REPO_B}
    assert {row["reason"] for row in gaps} == {"prompt_budget"}
    assert seeds[0].structured_data["prompt_version"] == PROMPT_VERSION


@pytest.mark.asyncio
async def test_fenced_v2_json_attributes_each_repo(engine) -> None:
    task_id = "t6-fence"
    _publish(engine, task_id, 1, REPO_A, published=True)
    _publish(engine, task_id, 1, REPO_B, published=True)
    store = _Store()
    store.hits[REPO_A] = [_hit(REPO_A, "src/main.py", "alpha body")]
    store.hits[REPO_B] = [_hit(REPO_B, "src/main.py", "beta body")]

    def respond(prompt: str) -> str:
        rows = [
            (url, ["src/main.py"], PATH_A if url == REPO_A else PATH_B)
            for url in _urls_in_prompt(prompt)
        ]
        return "```json\n" + _v2_payload(rows) + "\n```"

    result, _seeds = await _run(
        engine,
        store,
        _Gateway(respond),
        goal="fence",
        ingested=[REPO_A, REPO_B],
        task_id=task_id,
    )
    paths = {row["repo_url"]: row["path"] for row in _insights(result, "execution_path")}
    assert paths == {REPO_A: PATH_A, REPO_B: PATH_B}


@pytest.mark.asyncio
async def test_legacy_task_keeps_single_query_and_regex_salvage(engine) -> None:
    store = _Store()
    store.legacy_hits = [_hit(REPO_A, "legacy.py", "LEGACY_HIT")]
    valid = _Gateway(
        lambda _prompt: '{"core_modules":["legacy.py"], "execution_path":"legacy path"}'
    )
    result, seeds = await _run(
        engine,
        store,
        valid,
        goal="legacy",
        ingested=[REPO_A, REPO_B],
        task_id="t6-legacy-valid",
    )
    prompt = _assert_one_understanding_call(valid)
    assert "## repo " not in prompt
    assert '"repositories"' not in prompt
    assert "LEGACY_HIT" in prompt
    assert [call[0] for call in store.calls] == ["query"]
    assert store.calls[0][2] == 5
    assert {row["repo_url"] for row in _insights(result, "core_module")} == {REPO_A}
    assert _insights(result, "core_module")[0]["module"] == "legacy.py"
    assert seeds[0].structured_data["primary_repo"] == REPO_A
    assert {row["repo_url"] for row in _insights(result, "repo_summary")} == {REPO_A, REPO_B}

    salvage_store = _Store()
    salvage = _Gateway(
        lambda _prompt: 'noise "core_modules": ["legacy_mod.py"] "execution_path": "salvaged-path"'
    )
    salvaged, _seeds = await _run(
        engine,
        salvage_store,
        salvage,
        goal="salvage",
        ingested=[REPO_A],
        task_id="t6-legacy-salvage",
    )
    _assert_one_understanding_call(salvage)
    modules = [row["module"] for row in _insights(salvaged, "core_module")]
    assert any("legacy_mod.py" in module for module in modules)
    assert _insights(salvaged, "execution_path")[0]["path"] == "salvaged-path"
    assert _insights(salvaged, "execution_path")[0]["repo_url"] == REPO_A
    assert [call[0] for call in salvage_store.calls] == ["query"]
