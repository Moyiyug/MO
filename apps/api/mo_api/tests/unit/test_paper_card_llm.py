"""Card extraction with a fake gateway. No live model calls."""

from __future__ import annotations

import json

from mo_api.adapters.model_gateway.recipes import get_recipe
from mo_api.adapters.model_gateway.structured import strict_schema_problems
from mo_api.models.model import ModelRole, ThinkingLevel
from mo_api.models.paper import PaperIds, PaperRecord
from mo_api.services.papers.card_llm import (
    CARD_SCHEMA,
    build_card_messages,
    extract_card,
    load_prompt,
    parse_card,
)


def _record() -> PaperRecord:
    return PaperRecord(
        ids=PaperIds(arxiv_id="1603.09320"),
        title="Efficient HNSW",
        year=2018,
        abstract="A graph.",
        sources=["arxiv"],
    )


def _payload(**overrides) -> dict:
    data = {
        "problem": {"text": "暴力搜索太慢", "quote": "Brute force is slow.", "section": "Introduction"},
        "method": {"text": "分层近邻图", "quote": "We build a hierarchical graph.", "section": "Method"},
        "rationale": {"text": "上层跳得远", "quote": "Long links skip far.", "section": "Method"},
        "setup": {"text": "在 SIFT 上测", "quote": "We evaluate on SIFT.", "section": "Experiments"},
        "limitations": {"text": "只测了静态集", "quote": "We study static sets.", "section": "Limitations"},
        "key_numbers": [
            {"metric": "recall", "value": "0.95", "setting": "SIFT M=16", "quote": "Recall reaches 0.95."}
        ],
    }
    data.update(overrides)
    return data


def test_schema_is_strict():
    assert strict_schema_problems(CARD_SCHEMA) == []


def test_messages_contain_title_role_and_excerpts():
    excerpts = "[Method]\nWe build a hierarchical graph."
    messages = build_card_messages(_record(), "original", ["hnswlib"], excerpts)
    user = messages[1]["content"]
    assert "Efficient HNSW" in user
    assert "original" in user
    assert "We build a hierarchical graph." in user
    assert "[Method]" in user
    assert "hnswlib" in user


def test_prompt_loaded():
    prompt = load_prompt()
    assert "只能" in prompt or "片段之外" in prompt
    assert "quote" in prompt
    assert messages_system_is_the_file(prompt)


def messages_system_is_the_file(prompt: str) -> bool:
    messages = build_card_messages(_record(), "survey", ["hnswlib"], "excerpt")
    return messages[0]["content"] == prompt


def test_parse_ok():
    raw, error = parse_card(json.dumps(_payload(), ensure_ascii=False), "stop")
    assert error is None
    assert raw["rationale"]["text"] == "上层跳得远"
    assert raw["key_numbers"][0]["value"] == "0.95"


def test_parse_missing_fields_filled_empty():
    raw, error = parse_card(json.dumps({"problem": {"text": "只有问题"}}), "stop")
    assert error is None
    assert raw["problem"]["text"] == "只有问题"
    assert raw["problem"]["quote"] == ""
    assert raw["problem"]["section"] == ""
    assert raw["method"] == {"text": "", "quote": "", "section": ""}
    assert raw["key_numbers"] == []


def test_parse_truncated_json_repaired():
    text = '{"problem":{"text":"慢","quote":"slow.","section":"Intro"},"key_numbers":[{"metric":"recall","value":"0.9"'
    raw, error = parse_card(text, "length")
    assert error == "TRUNCATED"
    assert raw["problem"]["quote"] == "slow."
    assert raw["method"]["text"] == ""
    assert raw["key_numbers"][0]["value"] == "0.9"


class _Gateway:
    def __init__(self, reply=None, exc: Exception | None = None):
        self.reply = reply
        self.exc = exc
        self.calls = 0

    async def complete_recipe_structured(self, recipe_id, messages, **kwargs):
        self.calls += 1
        assert recipe_id == "paper.extract_card"
        assert kwargs["tool_name"] == "fill_paper_card"
        if self.exc is not None:
            raise self.exc
        return self.reply


async def test_model_error_returns_draft_with_error():
    gateway = _Gateway(exc=RuntimeError("down"))
    draft = await extract_card(gateway, _record(), "original", ["hnswlib"], "excerpt")
    assert gateway.calls == 1
    assert draft.error == "MODEL_ERROR"
    assert draft.raw == {}


def test_recipe_registered():
    recipe = get_recipe("paper.extract_card")
    assert recipe.role == ModelRole.FAST
    assert recipe.thinking == ThinkingLevel.OFF
    assert recipe.json_mode is True
    assert recipe.max_tokens == 2048
