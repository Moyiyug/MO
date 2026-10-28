"""Offline tests for wrapping legacy Agent domain tools as kernel ToolSpecs."""

from __future__ import annotations

from typing import Any, Literal

import pytest
from pydantic import BaseModel, Field

from mo_api.agents.tools.contracts import AgentToolContext, AgentToolDefinition
from mo_api.agents.tools.registry import sanitize_summary, timeout_for
from mo_api.kernel.tools.domain import catalog_from_registry, wrap_definition
from mo_api.kernel.tools.registry import ToolSet
from mo_api.kernel.tools.schema import ToolContext, ToolError
from mo_api.models.agent import AgentToolError, AgentToolResult


class _Args(BaseModel):
    q: str = Field(min_length=1)


class _Data(BaseModel):
    status: str
    api_key: str = ""
    note: str = ""


def _definition(
    *,
    name: str = "demo.read",
    description: str = "Read something",
    mutating: bool = False,
    risk: Literal["low", "medium", "high"] = "low",
    timeout_s: float | None = None,
    handler: Any = None,
    data_model: type[BaseModel] = _Data,
) -> AgentToolDefinition[Any, Any]:
    async def _unused(context: AgentToolContext, args: _Args) -> AgentToolResult[Any]:
        raise AssertionError("handler should not run")

    return AgentToolDefinition(
        name=name,
        version="1",
        description=description,
        args_model=_Args,
        data_model=data_model,
        risk=risk,
        mutating=mutating,
        handler=handler or _unused,
        timeout_s=timeout_s,
    )


def _context(**services: Any) -> ToolContext:
    return ToolContext(session_id="sess-1", call_id="call-9", workspace="/tmp/w", services=dict(services))


@pytest.mark.parametrize(
    ("mutating", "risk", "effect"),
    [
        (False, "low", "read"),
        (False, "medium", "read"),
        (False, "high", "read"),
        (True, "low", "write"),
        (True, "medium", "write"),
        (True, "high", "cost"),
    ],
)
def test_effect_mapping(mutating: bool, risk: Literal["low", "medium", "high"], effect: str) -> None:
    defn = _definition(name="demo.tool", description="mapped", mutating=mutating, risk=risk)
    spec = wrap_definition(defn)

    assert spec.name == "demo.tool"
    assert spec.description == "mapped"
    assert spec.args_model is _Args
    assert spec.effect == effect
    assert spec.timeout_s == timeout_for(defn)


def test_timeout_follows_legacy_rules() -> None:
    read = wrap_definition(_definition(mutating=False, risk="low"))
    write = wrap_definition(_definition(name="demo.write", mutating=True, risk="medium"))
    explicit = wrap_definition(_definition(name="demo.custom", timeout_s=15))
    long = wrap_definition(
        _definition(name="research_read.scout_papers", mutating=True, risk="high")
    )

    assert read.timeout_s == 120.0
    assert write.timeout_s == 300.0
    assert explicit.timeout_s == 15.0
    assert long.timeout_s == 1200.0
    assert long.effect == "cost"


async def test_ok_result_passthrough_is_sanitized() -> None:
    seen: list[AgentToolContext] = []

    async def handler(context: AgentToolContext, args: _Args) -> AgentToolResult[Any]:
        seen.append(context)
        return AgentToolResult(
            ok=True,
            data=_Data(status="ready", api_key="secret-value", note="hello"),
            task_id="task-1",
            evidence_ids=["ev-1"],
        )

    spec = wrap_definition(_definition(handler=handler))
    facade = object()
    got = await spec.handler(
        _context(conversation_id="conv-1", turn_id="turn-9", dependencies=facade),
        _Args(q="papers"),
    )

    expected = sanitize_summary(
        AgentToolResult(
            ok=True,
            data=_Data(status="ready", api_key="secret-value", note="hello"),
            task_id="task-1",
            evidence_ids=["ev-1"],
        ).model_dump(mode="json")
    )
    assert got == expected
    assert got["ok"] is True
    assert got["data"]["status"] == "ready"
    assert got["data"]["note"] == "hello"
    assert got["data"]["api_key"] == "[redacted]"
    assert "secret-value" not in str(got)
    assert seen == [
        AgentToolContext(
            conversation_id="conv-1",
            turn_id="turn-9",
            call_id="call-9",
            dependencies=facade,
        )
    ]


async def test_conversation_id_key_and_missing_services() -> None:
    seen: list[AgentToolContext] = []

    async def handler(context: AgentToolContext, args: _Args) -> AgentToolResult[Any]:
        seen.append(context)
        return AgentToolResult(ok=True, data=None, evidence_ids=[])

    spec = wrap_definition(_definition(handler=handler), conversation_id_key="notebook_id")
    got = await spec.handler(
        _context(notebook_id="nb-7", conversation_id="ignored"),
        _Args(q="x"),
    )

    assert seen[0].conversation_id == "nb-7"
    assert seen[0].turn_id == ""
    assert seen[0].dependencies is None
    assert got["ok"] is True
    assert got["data"] is None


async def test_error_result_raises_tool_error() -> None:
    async def handler(context: AgentToolContext, args: _Args) -> AgentToolResult[Any]:
        return AgentToolResult(
            ok=False,
            evidence_ids=[],
            error=AgentToolError(
                code="TASK_STATE_CONFLICT",
                message="Execution cannot start",
                resolution="Approve the current plan before execution",
                retryable=True,
            ),
        )

    spec = wrap_definition(
        _definition(
            name="execution_manage.start_execution",
            mutating=True,
            risk="high",
            handler=handler,
        )
    )
    with pytest.raises(ToolError) as exc:
        await spec.handler(_context(conversation_id="conv-1", turn_id="turn-1"), _Args(q="go"))

    assert exc.value.code == "TASK_STATE_CONFLICT"
    assert exc.value.message == "Execution cannot start"
    assert exc.value.resolution == "Approve the current plan before execution"
    assert exc.value.retryable is True
    assert exc.value.to_payload() == {
        "ok": False,
        "error": {
            "code": "TASK_STATE_CONFLICT",
            "message": "Execution cannot start",
            "resolution": "Approve the current plan before execution",
            "retryable": True,
        },
    }


async def test_invalid_data_raises_invalid_tool_result() -> None:
    calls = 0

    async def handler(context: AgentToolContext, args: _Args) -> AgentToolResult[Any]:
        nonlocal calls
        calls += 1
        return AgentToolResult[dict](ok=True, data={"unexpected": True}, evidence_ids=[])

    spec = wrap_definition(_definition(handler=handler))
    with pytest.raises(ToolError) as exc:
        await spec.handler(_context(), _Args(q="task-1"))

    assert calls == 1
    assert exc.value.code == "INVALID_TOOL_RESULT"
    assert exc.value.message == "Tool output did not match the registered schema"
    assert exc.value.resolution == "Fix the tool handler contract before retrying"
    assert exc.value.retryable is False


def test_catalog_matches_legacy_names_and_hash_is_stable() -> None:
    from mo_api.agents.tools.domain_tools import build_agent_tool_registry

    registry = build_agent_tool_registry(object())
    catalog = catalog_from_registry(registry)
    legacy_names = sorted(defn.name for defn in registry.all())

    assert legacy_names
    assert catalog.names() == legacy_names
    assert "research_read.list_evidence" in catalog.names()
    assert all("@" not in name for name in catalog.names())
    by_name = {defn.name: defn for defn in registry.all()}
    for name in catalog.names():
        spec = catalog.get(name)
        defn = by_name[name]
        assert spec is not None
        expected = "read" if not defn.mutating else ("cost" if defn.risk == "high" else "write")
        assert spec.effect == expected
        assert spec.timeout_s == timeout_for(defn)
        assert spec.description == defn.description
        assert spec.args_model is defn.args_model

    def frozen_hash() -> str:
        built = catalog_from_registry(build_agent_tool_registry(object()))
        return ToolSet.of(built.select(list(reversed(built.names())))).hash

    first = frozen_hash()
    second = frozen_hash()
    assert first == second
    assert len(first) == 16
