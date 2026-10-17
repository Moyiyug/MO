"""Offline end-to-end paper scout. Hand-written sources, fake gateway, no live calls.

Rewrite goldens with UPDATE_GOLDEN=1. The files lock selection, not the quality-gate constants.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx

import mo_api.adapters.paper_sources.arxiv  # noqa: F401  (register the source)
import mo_api.adapters.paper_sources.crossref  # noqa: F401
import mo_api.adapters.paper_sources.openalex  # noqa: F401
import mo_api.adapters.paper_sources.semantic_scholar  # noqa: F401
import mo_api.storage.tables  # noqa: F401  (register tables before the engine fixture)
from mo_api.adapters.model_gateway.structured import StructuredReply
from mo_api.adapters.paper_sources import http as http_module
from mo_api.config import Settings
from mo_api.services.mechanism.source import RepoSource
from mo_api.services.paper_render import render_papers_markdown
from mo_api.services.papers.run import run_paper_scout

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "papers"
_SCENARIOS = _FIXTURES / "scenarios"
_GOLDEN = _FIXTURES / "golden"
_SOURCES = ["arxiv", "openalex", "semantic_scholar", "crossref"]
_SKIPPED_LINE = "论文来源暂不可用，本次未做论文调研。"
_EMPTY_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"></feed>
"""


class _Evidence:
    def __init__(self) -> None:
        self.items = []

    def add(self, item):
        self.items.append(item)
        return item.id


class _Gateway:
    def __init__(self, cards: dict[str, dict]) -> None:
        self.cards = cards
        self.calls: list[str] = []

    async def complete_recipe_structured(self, recipe_id, messages, tool_name, schema):
        self.calls.append(recipe_id)
        if recipe_id == "paper.query_fill":
            text = '{"queries":[]}'
        else:
            payload = json.loads(messages[-1]["content"])
            title = payload["title"]
            if title not in self.cards:
                raise AssertionError(f"no card fixture for title {title!r}")
            text = json.dumps(self.cards[title], ensure_ascii=False)
        return StructuredReply(text=text, finish_reason="stop", mode="strict_tool")


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        paper_scout=True,
        paper_scout_sources=list(_SOURCES),
        paper_scout_max_repos=2,
        paper_scout_max_papers_per_repo=4,
        paper_scout_max_papers_total=8,
        paper_scout_max_calls=9,
        paper_scout_max_requests=60,
        paper_scout_min_score=0.45,
        paper_scout_citation_fanout=50,
        semantic_scholar_api_key="",
        openalex_api_key="",
        paper_scout_contact_email="",
    )


def _load(scenario: str) -> dict:
    root = _SCENARIOS / scenario
    manifest = json.loads((root / "scenario.json").read_text(encoding="utf-8"))
    manifest["root"] = root
    cards_path = root / "cards.json"
    manifest["cards"] = json.loads(cards_path.read_text(encoding="utf-8")) if cards_path.exists() else {}
    return manifest


def _read(root: Path, name: str) -> str:
    return (root / name).read_text(encoding="utf-8")


def _json_file(root: Path, name: str):
    return json.loads((root / name).read_text(encoding="utf-8"))


def _corpus(root: Path) -> str:
    chunks = [path.read_text(encoding="utf-8") for path in sorted(root.glob("*.html"))]
    for path in sorted(root.glob("*.json")):
        chunks.append(_abstracts(json.loads(path.read_text(encoding="utf-8"))))
    return "\n".join(chunks)


def _abstracts(payload) -> str:
    found: list[str] = []
    if isinstance(payload, dict):
        index = payload.get("abstract_inverted_index")
        if isinstance(index, dict):
            placed = []
            for word, positions in index.items():
                for position in positions or []:
                    placed.append((int(position), str(word)))
            placed.sort()
            found.append(" ".join(word for _, word in placed))
        found.extend(_abstracts(value) for value in payload.values())
    elif isinstance(payload, list):
        found.extend(_abstracts(item) for item in payload)
    return "\n".join(part for part in found if part)


def _router(manifest: dict, seen: list[str]):
    root: Path = manifest["root"]
    down = set(manifest.get("down") or [])

    def handler(request: httpx.Request) -> httpx.Response:
        host = (request.url.host or "").lower()
        path = request.url.path
        hint = ""
        if request.url.params.get("id_list"):
            hint = " id=" + request.url.params.get("id_list", "")[:40]
        elif request.url.params.get("filter"):
            hint = " filter=" + request.url.params.get("filter", "")[:80]
        elif request.url.params.get("search_query") or request.url.params.get("search"):
            hint = " search"
        seen.append(f"{host}{path}{hint}")
        if host == "api.semanticscholar.org" or "semantic_scholar" in down and host.endswith("semanticscholar.org"):
            return httpx.Response(500, text="down")
        if "arxiv" in down and host in {"export.arxiv.org", "arxiv.org"}:
            return httpx.Response(500, text="down")
        if "openalex" in down and host == "api.openalex.org":
            return httpx.Response(500, text="down")
        if "crossref" in down and host == "api.crossref.org":
            return httpx.Response(500, text="down")
        if host == "export.arxiv.org" and path == "/api/query":
            id_list = request.url.params.get("id_list", "")
            if id_list == "1706.03762":
                return httpx.Response(200, text=_read(root, "arxiv_probe.xml"))
            if "1603.09320" in id_list:
                return httpx.Response(200, text=_read(root, "arxiv_1603.09320.xml"))
            if "1702.08734" in id_list:
                return httpx.Response(200, text=_read(root, "arxiv_1702.08734.xml"))
            return httpx.Response(200, text=_EMPTY_FEED)
        if host == "arxiv.org" and path.startswith("/html/"):
            arxiv_id = path.rsplit("/", 1)[-1]
            return httpx.Response(200, text=_read(root, f"html_{arxiv_id}.html"))
        if host == "api.openalex.org" and path == "/works":
            filt = request.url.params.get("filter", "")
            if not filt:
                return httpx.Response(200, json=_json_file(root, "openalex_probe.json"))
            if filt.startswith("ids.arxiv:"):
                arxiv_id = filt.split(":", 1)[1]
                work_id = {"1603.09320": "W160309320", "1702.08734": "W170208734"}[arxiv_id]
                return httpx.Response(200, json={"results": [_json_file(root, f"openalex_{work_id}.json")]})
            if filt.startswith("cites:"):
                work_id = filt.split(":", 1)[1]
                return httpx.Response(200, json=_json_file(root, f"openalex_cites_{work_id}.json"))
            return httpx.Response(200, json={"results": []})
        if host == "api.openalex.org" and path.startswith("/works/"):
            work_id = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json=_json_file(root, f"openalex_{work_id}.json"))
        if host == "api.crossref.org" and path == "/works":
            return httpx.Response(200, json=_json_file(root, "crossref_probe.json"))
        raise AssertionError(f"unexpected http host={host} path={path}")

    return httpx.MockTransport(handler)


def _sources_for(manifest: dict) -> dict[str, RepoSource]:
    root: Path = manifest["root"]
    found = {}
    for repo in manifest["repos"]:
        found[repo["url"]] = RepoSource(
            source_uri=repo["url"],
            snapshot_ref=None,
            files={"README.md": _read(root, repo["readme"])},
        )
    return found


def _bind(monkeypatch, engine, sources: dict[str, RepoSource]) -> None:
    async def _no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(http_module, "_default_sleep", _no_sleep)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    monkeypatch.setattr(
        "mo_api.services.papers.run.load_source",
        lambda task_id, plan_version, url: sources.get(url),
    )


def _round(value):
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, list):
        return [_round(item) for item in value]
    if isinstance(value, dict):
        return {key: _round(item) for key, item in value.items()}
    return value


def _canonical(result) -> dict:
    data = json.loads(result.model_dump_json())
    data["evidence_index"] = {key: "evidence" for key in sorted(data["evidence_index"])}
    return _round(data)


def _quotes(result) -> list[str]:
    found = []
    for card in result.cards:
        for name in ("problem", "method", "rationale", "setup", "limitations"):
            field = getattr(card, name)
            if field is not None and field.verified and field.quote:
                found.append(field.quote)
        for number in card.key_numbers:
            if number.verified and number.quote:
                found.append(number.quote)
    return found


def _assert_budget(result, settings, http_seen, gateway: _Gateway) -> None:
    assert result.calls_used <= settings.paper_scout_max_calls
    assert len(http_seen) <= settings.paper_scout_max_requests
    assert gateway.calls.count("paper.query_fill") <= 2  # at most one fill per repo
    assert all(call in {"paper.extract_card", "paper.query_fill"} for call in gateway.calls)


def _assert_quotes(result, corpus: str) -> None:
    for quote in _quotes(result):
        assert quote in corpus


def _match_golden(name: str, result) -> None:
    _GOLDEN.mkdir(parents=True, exist_ok=True)
    path = _GOLDEN / f"{name}.json"
    payload = _canonical(result)
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if os.environ.get("UPDATE_GOLDEN") == "1":
        path.write_text(text, encoding="utf-8", newline="\n")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == payload


async def _run(monkeypatch, engine, scenario: str):
    manifest = _load(scenario)
    settings = _settings()
    seen: list[str] = []
    gateway = _Gateway(manifest["cards"])
    _bind(monkeypatch, engine, _sources_for(manifest))
    result = await run_paper_scout(
        task_id=f"task-{scenario}",
        plan_version=1,
        repo_urls=[repo["url"] for repo in manifest["repos"]],
        goal=manifest["goal"],
        gateway=gateway,
        evidence_service=_Evidence(),
        settings=settings,
        http_transport=_router(manifest, seen),
        embed=None,
        this_year=2026,
    )
    return result, settings, seen, gateway, manifest


async def test_hnswlib_selects_three_roles_and_rejects_three(monkeypatch, engine) -> None:
    result, settings, seen, gateway, manifest = await _run(monkeypatch, engine, "hnswlib")
    assert result.status != "failed"
    assert result.skip_reason is None
    by_role = {pick.role: pick.paper_key for pick in result.picks}
    assert by_role == {
        "original": "arxiv:1603.09320",
        "survey": "doi:10.1145/survey",
        "benchmark": "arxiv:1807.05614",
    }
    rejected = {row["reason_code"]: row["title"] for row in result.rejected_preview}
    assert rejected == {
        "low_quality_venue": "Predatory ANN Journal",
        "retracted": "Withdrawn photo labeling note",
        "off_topic": "Image classification with convolutional nets",
    }
    assert all(card.status != "template" for card in result.cards)
    survey = next(card for card in result.cards if card.paper_key == "doi:10.1145/survey")
    original = next(card for card in result.cards if card.paper_key == "arxiv:1603.09320")
    assert survey.fulltext_kind == "abstract_only"
    assert original.fulltext_kind == "arxiv_html"
    assert original.rationale is not None and original.rationale.verified is False
    _assert_budget(result, settings, seen, gateway)
    _assert_quotes(result, _corpus(manifest["root"]))
    assert result.evidence_index
    _match_golden("hnswlib", result)


async def test_faiss_and_hnswlib_share_one_benchmark_card(monkeypatch, engine) -> None:
    result, settings, seen, gateway, manifest = await _run(monkeypatch, engine, "faiss_vs_hnswlib")
    assert result.status != "failed"
    shared = [pick for pick in result.picks if pick.paper_key == "arxiv:1807.05614"]
    assert len(shared) == 2
    assert {pick.repo_url for pick in shared} == {
        "https://github.com/nmslib/hnswlib",
        "https://github.com/facebookresearch/faiss",
    }
    assert sum(1 for card in result.cards if card.paper_key == "arxiv:1807.05614") == 1
    faiss = [pick for pick in result.picks if pick.paper_key == "arxiv:1702.08734"]
    assert len(faiss) == 1
    assert faiss[0].role == "original"
    assert faiss[0].repo_url == "https://github.com/facebookresearch/faiss"
    assert all(card.status != "template" for card in result.cards)
    _assert_budget(result, settings, seen, gateway)
    _assert_quotes(result, _corpus(manifest["root"]))
    _match_golden("faiss_vs_hnswlib", result)


async def test_offline_sources_skip_with_one_line(monkeypatch, engine) -> None:
    result, settings, seen, gateway, _manifest = await _run(monkeypatch, engine, "offline")
    assert result.status == "skipped"
    assert result.skip_reason == "论文来源暂不可用"
    assert result.picks == []
    assert result.cards == []
    markdown = render_papers_markdown(result, lambda text: text)
    assert markdown == _SKIPPED_LINE
    assert "\n" not in markdown
    _assert_budget(result, settings, seen, gateway)
    assert gateway.calls == []
    assert len(seen) == 4
    _match_golden("offline", result)


def test_fresh_interpreter_registers_sources_by_importing_the_scout() -> None:
    """A new interpreter imports only the scout module, never the source adapters."""
    script = """
import asyncio
import json

import httpx

import mo_api.services.papers.run
from mo_api.adapters.paper_sources.http import SourceHttp
from mo_api.adapters.paper_sources.registry import SourceRegistry
from mo_api.config import Settings

def _refuse(request):
    raise AssertionError("live http")

settings = Settings(
    _env_file=None,
    paper_scout_sources=["arxiv", "openalex", "semantic_scholar", "crossref"],
    semantic_scholar_api_key="",
    openalex_api_key="",
    paper_scout_contact_email="",
)
http = SourceHttp(
    timeout_s=1.0,
    max_requests=1,
    contact_email="",
    transport=httpx.MockTransport(_refuse),
)
try:
    registry = SourceRegistry.from_settings(settings, http)
    payload = {
        "names": [source.name for source in registry._sources],
        "types": [type(source).__name__ for source in registry._sources],
    }
finally:
    asyncio.run(http._client.aclose())
print(json.dumps(payload))
"""
    env = {
        key: os.environ[key]
        for key in ("PATH", "SYSTEMROOT", "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP")
        if key in os.environ
    }
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[3])
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    completed = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "paper source unknown" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["names"] == ["arxiv", "openalex", "semantic_scholar", "crossref"]
    assert payload["types"] == [
        "ArxivSource",
        "OpenAlexSource",
        "SemanticScholarSource",
        "CrossrefSource",
    ]
