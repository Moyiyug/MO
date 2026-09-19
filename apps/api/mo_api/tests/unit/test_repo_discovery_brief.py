"""RepoDiscovery brief 单测：点名抽取、补漏查询清洗、DiscoveryBrief LLM（F-015）。

假网关、禁止真实联网/扣费。
"""

from __future__ import annotations

import json

from mo_api.adapters.model_gateway.gateway import ModelCallError
from mo_api.adapters.model_gateway.profiles import ModelConfigError
from mo_api.models.repo_discovery import DiscoveryBrief
from mo_api.workflows.nodes.repo_discovery_brief import (
    extract_named_repos,
    generate_discovery_brief,
    sanitize_fill_in_query,
)

_GOAL = "compare yolo frameworks"

_EXPECTED_PROMPT = """You help a research assistant pick GitHub software projects.
Return ONLY JSON with keys:
  intent: named_repo | framework_comparison | algorithm_survey | tooling | other
  domain: short English domain label
  named_in_user_text: GitHub owner/repo or brand names the user already mentioned
  recalled: up to 8 well-known open-source projects a researcher would actually open
            for this goal. Each item: {brand_name, owner_repo or null, reason, confidence}
            confidence is high or medium. Do NOT invent owner_repo if unsure — use null.
            Prefer canonical upstream repos, not tutorials, awesome-lists, or homework.
  fill_in_queries: 2 or 3 short English GitHub keyword queries to find projects you
            did not recall. No qualifiers (no stars:, fork:, org:). No awesome/tutorial/homework.
Research goal: compare yolo frameworks"""

_VALID_PAYLOAD = {
    "intent": "framework_comparison",
    "domain": "computer vision",
    "named_in_user_text": ["YOLO"],
    "recalled": [
        {
            "brand_name": "Ultralytics YOLO",
            "owner_repo": "ultralytics/ultralytics",
            "reason": "canonical YOLO implementation",
            "confidence": "high",
        }
    ],
    "fill_in_queries": ["object detection pytorch", "yolo v8"],
}


class _FakeProfile:
    id = "fake"


class _FakeGateway:
    def __init__(
        self,
        raw: str = "",
        *,
        select_error: Exception | None = None,
        complete_error: Exception | None = None,
    ) -> None:
        self.raw = raw
        self.select_error = select_error
        self.complete_error = complete_error
        self.select_kwargs: dict | None = None
        self.complete_kwargs: dict | None = None
        self.messages: list | None = None

    def select(self, **kwargs):
        self.select_kwargs = kwargs
        if self.select_error is not None:
            raise self.select_error
        return _FakeProfile()

    async def complete(self, profile, messages, **kwargs):
        self.messages = messages
        self.complete_kwargs = kwargs
        if self.complete_error is not None:
            raise self.complete_error
        return self.raw


def test_extract_named_repos_from_url_and_slash_token() -> None:
    text = "对比 https://github.com/langchain-ai/langchain 和 ultralytics/ultralytics"
    names = extract_named_repos(text)
    assert "langchain-ai/langchain" in names
    assert "ultralytics/ultralytics" in names


def test_extract_ignores_plain_words() -> None:
    assert extract_named_repos("了解图像识别前沿") == []


def test_extract_strips_git_suffix() -> None:
    names = extract_named_repos("https://github.com/Owner/Repo.git")
    assert names == ["Owner/Repo"]


def test_extract_ignores_tree_subpath() -> None:
    names = extract_named_repos("https://github.com/Owner/Repo/tree/main")
    assert names == ["Owner/Repo"]
    assert "Repo/tree" not in names
    assert "tree/main" not in names


def test_sanitize_fill_in_query_removes_qualifiers() -> None:
    cleaned = sanitize_fill_in_query(
        "yolo stars:>=200 fork:true archived:false org:ultralytics user:john cv"
    )
    assert cleaned == "yolo cv"
    assert "stars:" not in cleaned
    assert "fork:" not in cleaned
    assert "archived:" not in cleaned
    assert "org:" not in cleaned
    assert "user:" not in cleaned


async def test_generate_discovery_brief_valid_json() -> None:
    gateway = _FakeGateway(json.dumps(_VALID_PAYLOAD))
    brief = await generate_discovery_brief(_GOAL, gateway)

    assert isinstance(brief, DiscoveryBrief)
    assert brief.intent == "framework_comparison"
    assert brief.domain == "computer vision"
    assert brief.named_in_user_text == ["YOLO"]
    assert brief.recalled[0].owner_repo == "ultralytics/ultralytics"
    assert brief.fill_in_queries == ["object detection pytorch", "yolo v8"]
    assert gateway.select_kwargs == {
        "profile_id": "deepseek-flash",
        "need_json": True,
    }
    assert gateway.complete_kwargs is not None
    assert gateway.complete_kwargs.get("json_mode") is True
    assert gateway.complete_kwargs.get("thinking") == {"type": "disabled"}
    assert gateway.complete_kwargs.get("reasoning_effort") == "none"
    assert gateway.messages == [{"role": "user", "content": _EXPECTED_PROMPT}]


async def test_generate_discovery_brief_invalid_json_returns_none() -> None:
    gateway = _FakeGateway("not-json")
    assert await generate_discovery_brief(_GOAL, gateway) is None


async def test_generate_discovery_brief_too_many_queries_returns_none() -> None:
    payload = dict(_VALID_PAYLOAD)
    payload["fill_in_queries"] = ["a", "b", "c", "d"]
    gateway = _FakeGateway(json.dumps(payload))
    assert await generate_discovery_brief(_GOAL, gateway) is None


async def test_generate_discovery_brief_sanitizes_fill_in_queries() -> None:
    payload = dict(_VALID_PAYLOAD)
    payload["fill_in_queries"] = [
        "yolo stars:>=200",
        "org:ultralytics detection fork:true",
    ]
    gateway = _FakeGateway(json.dumps(payload))
    brief = await generate_discovery_brief(_GOAL, gateway)

    assert brief is not None
    assert brief.fill_in_queries == ["yolo", "detection"]
    for q in brief.fill_in_queries:
        assert q == sanitize_fill_in_query(q)
        assert "stars:" not in q
        assert "org:" not in q
        assert "fork:" not in q


async def test_generate_discovery_brief_strips_markdown_fence() -> None:
    raw = "```json\n" + json.dumps(_VALID_PAYLOAD) + "\n```"
    gateway = _FakeGateway(raw)
    brief = await generate_discovery_brief(_GOAL, gateway)
    assert isinstance(brief, DiscoveryBrief)
    assert brief.intent == "framework_comparison"


async def test_generate_discovery_brief_model_config_error_returns_none() -> None:
    gateway = _FakeGateway(select_error=ModelConfigError("no json profile"))
    assert await generate_discovery_brief(_GOAL, gateway) is None


async def test_generate_discovery_brief_model_call_error_returns_none() -> None:
    gateway = _FakeGateway(complete_error=ModelCallError("upstream failed"))
    assert await generate_discovery_brief(_GOAL, gateway) is None
