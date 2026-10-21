from __future__ import annotations

import asyncio
import json

import pytest
from pydantic import BaseModel

from mo_api.agents.tools import registry as registry_mod
from mo_api.agents.tools.contracts import AgentToolContext, AgentToolDefinition
from mo_api.agents.tools.registry import AgentToolRegistry, timeout_for
from mo_api.agents.tools.result_budget import tool_context_content
from mo_api.models.agent import AgentToolResult


class _Args(BaseModel):
    pass


class _Data(BaseModel):
    model_config = {"extra": "allow"}


def _definition(name, handler, *, mutating=False, timeout_s=None):
    return AgentToolDefinition(name=name, version="1", description="x", args_model=_Args, data_model=_Data,
                               risk="low", mutating=mutating, handler=handler, timeout_s=timeout_s)


def test_large_result_is_capped_with_a_read_more_hint():
    payload = {"ok": True, "task_id": "t1", "data": {"items": ["长" * 500] * 200}}
    out = json.loads(tool_context_content("research_read.list_evidence", payload, max_chars=5000))
    assert out["truncated"] is True and out["task_id"] == "t1" and out["original_chars"] > 5000
    assert "get_artifact_version" in out["note"]
    assert len(json.dumps(out, ensure_ascii=False)) < 5600
    small = {"ok": True, "data": {"a": 1}}
    assert json.loads(tool_context_content("x.y", small)) == small


def test_default_timeouts_by_kind():
    noop = lambda ctx, args: None  # noqa: E731
    assert timeout_for(_definition("report_manage.request_regeneration", noop, mutating=True)) >= 900
    assert timeout_for(_definition("plan_manage.approve_plan", noop, mutating=True)) == 300
    assert timeout_for(_definition("report_manage.get_report", noop)) == 120
    assert timeout_for(_definition("x.y", noop, timeout_s=5)) == 5


@pytest.mark.asyncio
async def test_slow_tool_returns_tool_timeout():
    async def slow(ctx, args):
        await asyncio.sleep(5)
        return AgentToolResult[dict](ok=True, data={})

    reg = AgentToolRegistry()
    reg.register(_definition("x.slow", slow, timeout_s=0.05))
    reg.register(_definition("x.slow_write", slow, mutating=True, timeout_s=0.05))
    ctx = AgentToolContext(conversation_id="c", turn_id="t", call_id="k")
    read = await reg.invoke(skill_id="s", skill_version="1", allowed_tools=frozenset({"x.slow@1", "x.slow_write@1"}),
                            tool_name="x.slow", tool_version="1", context=ctx, arguments={})
    assert read.error.code == "TOOL_TIMEOUT" and read.error.retryable and read.error.user_message
    write = await reg.invoke(skill_id="s", skill_version="1", allowed_tools=frozenset({"x.slow@1", "x.slow_write@1"}),
                             tool_name="x.slow_write", tool_version="1", context=ctx, arguments={})
    assert write.error.code == "TOOL_TIMEOUT" and not write.error.retryable
    assert "do not retry" in write.error.resolution


def test_artifact_kind_schema_matches_the_enum():
    import typing

    from mo_api.agents.tools.domain_tools import ArtifactArgs, ArtifactKind
    from mo_api.models.research_artifact import ArtifactType

    assert set(typing.get_args(ArtifactKind)) == {a.value for a in ArtifactType}
    assert "enum" in str(ArtifactArgs.model_json_schema()["properties"]["artifact_type"])


def test_base_version_schema_tells_the_model_to_leave_it_null() -> None:
    from mo_api.agents.tools.domain_tools import RegenerateReportArgs, RewriteSentenceArgs

    for model in (RegenerateReportArgs, RewriteSentenceArgs):
        description = model.model_json_schema()["properties"]["base_version"].get("description", "")
        assert "Leave null" in description


def test_guessed_section_key_is_refused_before_the_approval_card() -> None:
    from mo_api.agents.runtime import _unknown_section_key

    bad = _unknown_section_key(
        "report_manage.request_regeneration", {"target_kind": "section", "target_key": "validation_plan"}
    )
    assert bad is not None and "experiment_plan" in bad.message and bad.retryable
    assert _unknown_section_key(
        "report_manage.request_regeneration", {"target_kind": "section", "target_key": "experiment_plan"}
    ) is None
    assert _unknown_section_key("report_manage.rewrite_sentence", {"section_key": "nope"}) is not None
