"""Spawn the research worker with an explicit env dict. The parent os.environ is never written."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys

from ..repo_ingest.worker_client import _CHILD_ENV_KEYS, _api_root, _kill_posix_group
from .base import PaperResearchError, WebResearchResult

WORKER_MODULE = "mo_api.adapters.paper_research.research_worker"
# Provider credentials and endpoints gpt-researcher / langchain read from the environment.
_PASS_THROUGH_PREFIXES = (
    "OPENAI_", "DEEPSEEK_", "DASHSCOPE_", "QWEN_", "TAVILY_", "AZURE_OPENAI_",
    "OLLAMA_", "OPENROUTER_", "VOYAGE_", "AIMLAPI_", "MINIMAX_", "ANTHROPIC_",
    "SEARX_", "SERPER_", "SERPAPI_", "SEARCHAPI_", "BING_", "GOOGLE_", "BRAVE_", "EXA_",
)
_MAX_STDOUT = 2 * 1024 * 1024


def child_env(updates: dict[str, str]) -> dict[str, str]:
    env: dict[str, str] = {}
    for name in _CHILD_ENV_KEYS:
        if name in os.environ:
            env[name] = os.environ[name]
    for name, value in os.environ.items():
        if name.startswith(_PASS_THROUGH_PREFIXES):
            env[name] = value
    env["PYTHONPATH"] = _api_root()
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(updates)
    return env


class ResearchWorkerClient:
    def __init__(self, *, argv: list[str] | None = None, timeout_seconds: float = 900.0) -> None:
        self._argv = argv or [sys.executable, "-m", WORKER_MODULE]
        self._timeout = timeout_seconds

    async def run(self, query: str, report_type: str, updates: dict[str, str]) -> WebResearchResult:
        payload = json.dumps({"query": query, "report_type": report_type}).encode("utf-8")
        proc = subprocess.Popen(
            self._argv,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            shell=False, env=child_env(updates), cwd=_api_root(),
            **({} if sys.platform == "win32" else {"start_new_session": True}),
        )
        try:
            stdout, _stderr = await asyncio.to_thread(proc.communicate, payload, self._timeout)
        except subprocess.TimeoutExpired:
            self._kill(proc)
            raise PaperResearchError("RESEARCH_WORKER_TIMEOUT") from None
        except BaseException:  # includes asyncio.CancelledError
            self._kill(proc)
            raise
        return self._parse(stdout)

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:
        if sys.platform == "win32":
            proc.kill()
        else:
            _kill_posix_group(proc)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass

    @staticmethod
    def _parse(stdout: bytes | None) -> WebResearchResult:
        if not stdout or len(stdout) > _MAX_STDOUT:
            raise PaperResearchError("RESEARCH_WORKER_FAILED")
        try:
            data = json.loads(stdout.decode("utf-8").strip().splitlines()[-1])
        except (ValueError, IndexError, UnicodeDecodeError):
            raise PaperResearchError("RESEARCH_WORKER_FAILED") from None
        if "error" in data:
            raise PaperResearchError(str(data["error"])[:500])
        return WebResearchResult.model_validate(data["result"])
