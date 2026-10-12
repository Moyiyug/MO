"""Layered structured output: strict tool schema, lenient parse, salvage, fallback."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from mo_api.adapters.model_gateway import gateway as gw
from mo_api.adapters.model_gateway.structured import (
    CLAIM_STANCE_SCHEMA,
    SLOT_VERBALIZATION_SCHEMA,
    StructuredReply,
    beta_base_url,
    strict_schema_problems,
    strict_tool,
)
from mo_api.models.reader_report import ClaimStanceResponse, SlotVerbalization
from mo_api.services.lenient_json import load_lenient


def test_mo_schemas_follow_deepseek_strict_rules():
    assert strict_schema_problems(SLOT_VERBALIZATION_SCHEMA) == []
    assert strict_schema_problems(CLAIM_STANCE_SCHEMA) == []
    bad = {"type": "object", "properties": {"a": {"type": "string", "maxLength": 3}}, "required": []}
    problems = strict_schema_problems(bad)
    assert any("maxLength" in p for p in problems) and any("required" in p for p in problems)
    assert any("additionalProperties" in p for p in problems)
    with pytest.raises(ValueError):
        strict_tool("x", "y", bad)
    assert strict_tool("write_chapter", "d", SLOT_VERBALIZATION_SCHEMA)["function"]["strict"] is True
    assert beta_base_url("https://api.deepseek.com") == "https://api.deepseek.com/beta"
    assert beta_base_url("https://api.deepseek.com/beta/") == "https://api.deepseek.com/beta"


@pytest.mark.parametrize(
    "raw",
    [
        '{"lead": [{"text": "甲。", "slot_ids": ["S1"]}], "paragraphs": [{"sentences": [{"text": "乙。", "slot_ids": ["S2"]}',  # truncated
        '{"lead": [{"text": "甲。", "slot_ids": ["S1"],}], "paragraphs": [{"sentences": [{"text": "乙。", "slot_ids": ["S2"]}]}],}',  # trailing commas
        '```json\n{"chapter": {"lead": ["甲。"], "paragraphs": [[{"text": "乙。", "slot_ids": "S2"}, {"text": 5}, 7]]}}\n```',  # wrapper + bad items
    ],
)
def test_malformed_chapter_json_keeps_the_good_items(raw):
    from mo_api.services.reader_report_llm import _normalize_json_text

    value, _repaired = load_lenient(_normalize_json_text(raw))
    out = SlotVerbalization.model_validate(value)
    texts = [s.text for s in out.lead] + [s.text for p in out.paragraphs for s in p.sentences]
    assert "甲。" in texts and "乙。" in texts
    assert all(isinstance(t, str) and t for t in texts)


def test_truncated_reply_drops_only_the_cut_sentence():
    out = SlotVerbalization.model_validate(
        {"lead": [{"text": "甲。", "slot_ids": []}], "paragraphs": [{"sentences": [
            {"text": "乙。", "slot_ids": ["S2"]}, {"text": "丙是", "slot_ids": ["S3"]}]}]}
    )
    out.drop_tail()
    assert [s.text for p in out.paragraphs for s in p.sentences] == ["乙。"]


def test_stance_judgments_salvage_per_item():
    out = ClaimStanceResponse.model_validate({"judgments": [
        {"pair_index": 0, "label": "supports", "confidence": 0.9},
        {"pair_index": "x", "label": "maybe", "confidence": 3},
    ]})
    assert [j.pair_index for j in out.judgments] == [0]


class _Store:
    def resolve_api_key(self, profile):
        return "k"

    def resolve_base_url(self, profile):
        return "https://api.deepseek.com"


def _gateway(monkeypatch, responses):
    sent = []
    g = gw.ModelGateway.__new__(gw.ModelGateway)
    g.store = _Store()
    profile = SimpleNamespace(
        id="deepseek-flash", provider="deepseek", model_name="deepseek-flash",
        capabilities=SimpleNamespace(tool_calling=True, json_mode=True), default_temperature=0.1,
    )
    monkeypatch.setattr(g, "_profile_for_completion", lambda role: profile, raising=False)
    monkeypatch.setattr(g, "_recipe_timeout", lambda recipe: 30.0, raising=False)
    monkeypatch.setattr(gw, "build_completion_kwargs", lambda profile, **kw: {"api_base": kw["base_url"], "tools": kw.get("tools"), "json": kw["json_mode"]})
    monkeypatch.setattr(gw, "_strict_tools_enabled", lambda: True)

    async def invoke(profile, kwargs, **_):
        sent.append(kwargs)
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(g, "_invoke_provider", invoke, raising=False)
    return g, sent


def _tool_response(arguments, finish="tool_calls"):
    call = SimpleNamespace(function=SimpleNamespace(name="write_chapter", arguments=arguments))
    return SimpleNamespace(choices=[SimpleNamespace(finish_reason=finish, message=SimpleNamespace(tool_calls=[call], content=None))], usage=None)


@pytest.mark.asyncio
async def test_gateway_uses_strict_tool_on_beta_and_reports_truncation(monkeypatch):
    g, sent = _gateway(monkeypatch, [_tool_response('{"lead": [', finish="length")])
    reply = await g.complete_recipe_structured("report.section", [], tool_name="write_chapter", schema=SLOT_VERBALIZATION_SCHEMA)
    assert reply.mode == "strict_tool" and reply.truncated
    assert sent[0]["api_base"].endswith("/beta")
    assert sent[0]["tools"][0]["function"]["strict"] is True
    assert sent[0]["tool_choice"]["function"]["name"] == "write_chapter"


@pytest.mark.asyncio
async def test_gateway_falls_back_to_json_object_when_beta_rejects(monkeypatch, caplog):
    content = SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content='{"lead": [], "paragraphs": []}'))], usage=None)
    g, sent = _gateway(monkeypatch, [gw.ModelCallError("bad", code="MODEL_REQUEST_INVALID"), content])
    with caplog.at_level(logging.WARNING, logger="mo_api.model_gateway"):
        reply = await g.complete_recipe_structured("report.section", [], tool_name="write_chapter", schema=SLOT_VERBALIZATION_SCHEMA)
    assert reply.mode == "json_object" and sent[1]["json"] is True and not sent[1]["api_base"].endswith("/beta")
    assert "STRICT_TOOL_REJECTED" in caplog.text


@pytest.mark.asyncio
async def test_unusable_answer_logs_the_exact_validation_error(caplog):
    from mo_api.services.reader_report_llm import ReaderReportStageError, _ReaderReportStageClient

    client = _ReaderReportStageClient.__new__(_ReaderReportStageClient)
    reply = StructuredReply(text='{"judgments": "nope"}', finish_reason="stop", mode="strict_tool")
    with caplog.at_level(logging.WARNING), pytest.raises(ReaderReportStageError):
        client._load_lenient_structured(reply.text, reply, ClaimStanceResponse, stage_name="claim_stance_check", section_key=None)
    assert "REPORT_STRUCTURED_INVALID" in caplog.text and "judgments" in caplog.text
