"""Paper scout orchestration with fake sources and a temporary database. No live calls."""

from __future__ import annotations

import json

import httpx

import mo_api.storage.tables  # noqa: F401  (register tables before the engine fixture)
from mo_api.adapters.model_gateway.structured import StructuredReply
from mo_api.config import Settings
from mo_api.models.paper import PaperIds, PaperRecord
from mo_api.services.mechanism.source import RepoSource
from mo_api.services.papers import run as run_module
from mo_api.services.papers.run import run_paper_scout

_REPO = "https://github.com/nmslib/hnswlib"
_PROBLEM = "Hierarchical graphs are slow to scan every stored vector."
_METHOD = "We build a navigable small world for nearest neighbor search."
_ABSTRACT = f"{_PROBLEM} {_METHOD}"


class _Evidence:
    def __init__(self) -> None:
        self.items = []

    def add(self, item):
        self.items.append(item)
        return item.id


class _Gateway:
    def __init__(self, *, card_text: str) -> None:
        self.card_text = card_text
        self.calls: list[str] = []

    async def complete_recipe_structured(self, recipe_id, messages, tool_name, schema):
        self.calls.append(recipe_id)
        if recipe_id == "paper.query_fill":
            text = '{"queries":[]}'
        else:
            text = self.card_text
        return StructuredReply(text=text, finish_reason="stop", mode="strict_tool")


class _Source:
    def __init__(self, records: list[PaperRecord]) -> None:
        self.name = "openalex"
        self.records = records

    async def probe(self) -> bool:
        return True

    async def get_by_ids(self, ids: PaperIds) -> PaperRecord | None:
        for record in self.records:
            if ids.arxiv_id and record.ids.arxiv_id == ids.arxiv_id:
                return record
            if ids.doi and record.ids.doi == ids.doi:
                return record
        return None

    async def search(self, query: str, limit: int = 10) -> list[PaperRecord]:
        return []

    async def references(self, ids: PaperIds, limit: int = 50) -> list[PaperRecord]:
        return []

    async def citations(self, ids: PaperIds, limit: int = 50) -> list[PaperRecord]:
        return []

    async def fulltext(self, record: PaperRecord):
        return None


class _Registry:
    def __init__(self, sources, status: dict[str, str]) -> None:
        self._sources = list(sources)
        self.status = dict(status)

    async def probe_all(self, timeout_s: float) -> dict[str, str]:
        return dict(self.status)

    def available(self):
        return [source for source in self._sources if self.status.get(source.name) == "ok"]

    def mark(self, name: str, status: str) -> None:
        self.status[name] = status


def _settings(**overrides) -> Settings:
    data = {"paper_scout": True, "paper_scout_max_calls": 9}
    data.update(overrides)
    return Settings(_env_file=None, **data)


def _bind(monkeypatch, engine, settings, registry, source: RepoSource | None = None, *, http_count=None):
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.config.get_settings", lambda: settings)
    monkeypatch.setattr(run_module.SourceRegistry, "from_settings", lambda settings, http: registry)
    if source is not None:
        monkeypatch.setattr(run_module, "load_source", lambda task_id, plan_version, url: source)
    if http_count is not None:
        real = run_module.SourceHttp

        class _Counting(real):
            def __init__(self, *args, **kwargs):
                http_count["n"] += 1
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(run_module, "SourceHttp", _Counting)


def _transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unexpected http {request.url}")

    return httpx.MockTransport(handler)


def _record(arxiv_id: str, title: str, abstract: str, cites: int) -> PaperRecord:
    return PaperRecord(
        ids=PaperIds(arxiv_id=arxiv_id),
        title=title,
        abstract=abstract,
        year=2018,
        venue="IEEE TPAMI",
        venue_type="journal",
        cited_by_count=cites,
        sources=["openalex"],
    )


def _readme(entries: list[tuple[str, str]]) -> str:
    blocks = [
        f"@article{{{key},\n  title = {{{title}}},\n  eprint = {{{arxiv}}},\n}}"
        for key, (title, arxiv) in enumerate(entries, start=1)
    ]
    return "# HNSW\n\n" + "\n".join(blocks) + "\n"


def _card_text() -> str:
    payload = {
        "problem": {"text": "扫描太慢", "quote": _PROBLEM, "section": "Abstract"},
        "method": {"text": "分层图", "quote": _METHOD, "section": "Method"},
        "rationale": {"text": "", "quote": "", "section": ""},
        "setup": {"text": "", "quote": "", "section": ""},
        "limitations": {"text": "", "quote": "", "section": ""},
        "key_numbers": [],
    }
    return json.dumps(payload)


def _run_kwargs(settings, gateway):
    return {
        "task_id": "task-scout",
        "plan_version": 1,
        "repo_urls": [_REPO],
        "goal": "hnswlib nearest neighbor search",
        "gateway": gateway,
        "evidence_service": _Evidence(),
        "settings": settings,
        "http_transport": _transport(),
        "embed": None,
        "this_year": 2026,
    }


async def test_disabled_returns_skipped_without_http(monkeypatch, engine) -> None:
    http_count = {"n": 0}
    settings = _settings(paper_scout=False)

    def _forbid(*args, **kwargs):
        raise AssertionError("registry built while disabled")

    monkeypatch.setattr(run_module.SourceRegistry, "from_settings", _forbid)
    _bind(monkeypatch, engine, settings, _Registry([], {}), http_count=http_count)
    monkeypatch.setattr(run_module.SourceRegistry, "from_settings", _forbid)
    result = await run_paper_scout(**_run_kwargs(settings, _Gateway(card_text=_card_text())))
    assert result.status == "skipped"
    assert result.skip_reason == "未开启论文调研"
    assert http_count["n"] == 0
    assert result.cards == []


async def test_all_sources_down_skipped_label(monkeypatch, engine) -> None:
    settings = _settings()
    registry = _Registry([_Source([])], {"openalex": "unavailable"})
    _bind(monkeypatch, engine, settings, registry)
    result = await run_paper_scout(**_run_kwargs(settings, _Gateway(card_text=_card_text())))
    assert result.status == "skipped"
    assert result.skip_reason == "论文来源暂不可用"
    assert result.source_status["openalex"] == "unavailable"


async def test_happy_path_hnswlib_fixture(monkeypatch, engine) -> None:
    record = _record(
        "1603.09320",
        "HNSW: Hierarchical Navigable Small World Graphs",
        _ABSTRACT,
        1200,
    )
    source = RepoSource(
        source_uri=_REPO,
        snapshot_ref="snap",
        files={"README.md": _readme([("HNSW paper", "1603.09320")])},
    )
    settings = _settings()
    evidence = _Evidence()
    gateway = _Gateway(card_text=_card_text())
    _bind(monkeypatch, engine, settings, _Registry([_Source([record])], {"openalex": "ok"}), source)
    kwargs = _run_kwargs(settings, gateway)
    kwargs["evidence_service"] = evidence
    result = await run_paper_scout(**kwargs)
    assert result.status == "ok"
    assert [pick.role for pick in result.picks] == ["original"]
    assert result.cards[0].status == "extracted"
    assert result.cards[0].problem is not None and result.cards[0].problem.verified is True
    verified = [
        field
        for field in (
            result.cards[0].problem,
            result.cards[0].method,
            result.cards[0].rationale,
            result.cards[0].setup,
            result.cards[0].limitations,
        )
        if field is not None and field.verified
    ]
    assert len(evidence.items) == len(verified)
    assert {item.locator for item in evidence.items} == {"card#problem", "card#method"}


async def test_call_budget_respected(monkeypatch, engine) -> None:
    abstract = f"{_ABSTRACT} The hnswlib index stores the vectors for this experiment."
    records = [
        _record("1603.09320", "Graph index alpha", abstract, 300),
        _record("1703.09321", "Hnswlib graph index beta", abstract, 200),
        _record("1803.09322", "Hnswlib graph index gamma", abstract, 100),
    ]
    source = RepoSource(
        source_uri=_REPO,
        snapshot_ref="snap",
        files={
            "README.md": _readme(
                [
                    ("alpha", "1603.09320"),
                    ("beta", "1703.09321"),
                    ("gamma", "1803.09322"),
                ]
            )
        },
    )
    settings = _settings(paper_scout_max_calls=1, paper_scout_max_papers_per_repo=4, paper_scout_max_papers_total=8)
    gateway = _Gateway(card_text=_card_text())
    _bind(monkeypatch, engine, settings, _Registry([_Source(records)], {"openalex": "ok"}), source)
    result = await run_paper_scout(**_run_kwargs(settings, gateway))
    assert gateway.calls == ["paper.extract_card"]
    assert len(result.cards) == 3
    assert sum(card.status == "template" for card in result.cards) == 2
    assert sum(card.status == "extracted" for card in result.cards) == 1


async def test_card_cache_hit_no_model_call(monkeypatch, engine) -> None:
    record = _record("1603.09320", "HNSW: Hierarchical Navigable Small World Graphs", _ABSTRACT, 1200)
    source = RepoSource(
        source_uri=_REPO,
        snapshot_ref="snap",
        files={"README.md": _readme([("HNSW paper", "1603.09320")])},
    )
    settings = _settings()
    gateway = _Gateway(card_text=_card_text())
    http_count = {"n": 0}
    _bind(
        monkeypatch,
        engine,
        settings,
        _Registry([_Source([record])], {"openalex": "ok"}),
        source,
        http_count=http_count,
    )
    kwargs = _run_kwargs(settings, gateway)
    first = await run_paper_scout(**kwargs)
    calls_after_first = len(gateway.calls)
    http_after_first = http_count["n"]
    assert calls_after_first >= 1
    assert http_after_first >= 1
    second = await run_paper_scout(**kwargs)
    assert len(gateway.calls) == calls_after_first
    assert http_count["n"] == http_after_first
    assert second.status == first.status
    assert second.cards[0].paper_key == first.cards[0].paper_key


async def test_unexpected_error_failed_status_no_raise(monkeypatch, engine) -> None:
    settings = _settings()
    _bind(monkeypatch, engine, settings, _Registry([_Source([])], {"openalex": "ok"}))

    def _boom(task_id, plan_version, url):
        raise RuntimeError("secret path D:/hidden")

    monkeypatch.setattr(run_module, "load_source", _boom)
    result = await run_paper_scout(**_run_kwargs(settings, _Gateway(card_text=_card_text())))
    assert result.status == "failed"
    assert result.skip_reason == "论文调研内部错误"
    assert "secret" not in (result.skip_reason or "")
    assert "RuntimeError" not in (result.skip_reason or "")
