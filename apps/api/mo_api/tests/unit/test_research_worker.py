"""Offline research-worker checks. Fake workers only; no network."""

from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
import sys

import pytest

from mo_api.adapters.paper_research.base import PaperResearchError, WebResearchResult, WebSource
from mo_api.adapters.paper_research.research_worker_client import ResearchWorkerClient, child_env

_COMPLETE = {
    "report": "r",
    "sources": [{"url": "https://example.com"}],
    "status": "complete",
}


def _argv(script: str) -> list[str]:
    return [sys.executable, "-c", script]


def test_child_env_keeps_provider_keys_and_drops_unrelated_ones(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("UNRELATED_SECRET", "y")
    env = child_env({"OPENAI_API_KEY": "from-update"})
    assert env["OPENAI_API_KEY"] == "from-update"
    assert "UNRELATED_SECRET" not in env


async def test_run_returns_a_complete_result_from_stdin_json() -> None:
    script = (
        "import json,sys\n"
        "request=json.loads(sys.stdin.read())\n"
        "assert request['query']=='q'\n"
        f"sys.stdout.write(json.dumps({{'result': {json.dumps(_COMPLETE)}}})+'\\n')\n"
    )
    result = await ResearchWorkerClient(argv=_argv(script), timeout_seconds=30).run(
        "q", "research_report", {}
    )
    assert result.status == "complete"
    assert result.report == "r"
    assert result.sources[0].url == "https://example.com"


async def test_child_sees_the_fast_llm_update() -> None:
    script = (
        "import json,os,sys\n"
        "sys.stdin.read()\n"
        "body={'report':os.environ['FAST_LLM'],'sources':[{'url':'https://example.com'}],'status':'complete'}\n"
        "sys.stdout.write(json.dumps({'result': body})+'\\n')\n"
    )
    result = await ResearchWorkerClient(argv=_argv(script), timeout_seconds=30).run(
        "q", "research_report", {"FAST_LLM": "vendor:model"}
    )
    assert result.report == "vendor:model"


async def test_parent_environment_stays_unchanged_across_concurrent_runs(monkeypatch) -> None:
    monkeypatch.setenv("FAST_LLM", "parent-value")
    script = (
        "import json,os,sys,time\n"
        "sys.stdin.read()\n"
        "time.sleep(0.2)\n"
        "body={'report':os.environ['FAST_LLM'],'sources':[{'url':'https://example.com'}],'status':'complete'}\n"
        "sys.stdout.write(json.dumps({'result': body})+'\\n')\n"
    )
    client = ResearchWorkerClient(argv=_argv(script), timeout_seconds=30)
    seen: list[str | None] = []

    async def watch() -> None:
        await asyncio.sleep(0.05)
        seen.append(os.environ.get("FAST_LLM"))

    first, second, _watched = await asyncio.gather(
        client.run("q", "research_report", {"FAST_LLM": "child-a"}),
        client.run("q", "research_report", {"FAST_LLM": "child-b"}),
        watch(),
    )
    assert seen == ["parent-value"]
    assert os.environ.get("FAST_LLM") == "parent-value"
    assert {first.report, second.report} == {"child-a", "child-b"}


async def test_worker_error_and_non_json_stdout_become_paper_research_errors() -> None:
    error_script = "import sys\nsys.stdin.read()\nsys.stdout.write('{\"error\":\"boom\"}\\n')\n"
    with pytest.raises(PaperResearchError, match="^boom$"):
        await ResearchWorkerClient(argv=_argv(error_script), timeout_seconds=30).run(
            "q", "research_report", {}
        )
    junk_script = "import sys\nsys.stdin.read()\nsys.stdout.write('not-json\\n')\n"
    with pytest.raises(PaperResearchError, match="RESEARCH_WORKER_FAILED"):
        await ResearchWorkerClient(argv=_argv(junk_script), timeout_seconds=30).run(
            "q", "research_report", {}
        )


async def test_timeout_kills_the_worker(monkeypatch) -> None:
    created: list[subprocess.Popen] = []
    real_popen = subprocess.Popen

    def tracking(*args, **kwargs):
        proc = real_popen(*args, **kwargs)
        created.append(proc)
        return proc

    monkeypatch.setattr(subprocess, "Popen", tracking)
    script = "import sys,time\nsys.stdin.read()\ntime.sleep(30)\n"
    with pytest.raises(PaperResearchError, match="RESEARCH_WORKER_TIMEOUT"):
        await ResearchWorkerClient(argv=_argv(script), timeout_seconds=0.5).run(
            "q", "research_report", {}
        )
    assert len(created) == 1
    assert created[0].poll() is not None


def test_worker_entry_writes_one_result_line(monkeypatch) -> None:
    from mo_api.adapters.paper_research import gpt_researcher_adapter, research_worker

    async def fake_conduct(query: str, report_type: str) -> WebResearchResult:
        assert query == "q"
        assert report_type == "research_report"
        return WebResearchResult(
            report="ok",
            sources=[WebSource(url="https://example.com")],
            status="complete",
        )

    monkeypatch.setattr(gpt_researcher_adapter, "_conduct_research", fake_conduct)
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"query":"q","report_type":"research_report"}'))
    captured = io.StringIO()
    monkeypatch.setattr(sys, "stdout", captured)
    code = research_worker.main()
    payload = json.loads(captured.getvalue().strip())
    assert code == 0
    assert payload["result"]["report"] == "ok"
    assert payload["result"]["status"] == "complete"
