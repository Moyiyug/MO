"""Versioned Agent skill and typed-tool registry tests (PRD F-017)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from pydantic import BaseModel, Field

from mo_api.models.agent import AgentToolResult


class _GetTaskArgs(BaseModel):
    task_id: str = Field(min_length=1)


class _GetTaskData(BaseModel):
    status: str


def test_initial_skill_versions_and_allowlists() -> None:
    from mo_api.agents.skills.catalog import build_skill_catalog

    catalog = build_skill_catalog()

    assert catalog.get("task-workflow", "1").allowed_tools == frozenset(
        {
            "task_manage.create_task@1",
            "task_manage.get_task@1",
            "task_manage.list_tasks@1",
            "plan_manage.get_plan@1",
            "plan_manage.submit_clarifications@1",
            "plan_manage.approve_plan@1",
            "plan_manage.request_replan@1",
            "execution_manage.start_execution@1",
            "execution_manage.get_execution_status@1",
            "execution_manage.resolve_step_approval@1",
            "research_read.search_repositories@1",
            "task_manage.find_tasks@1",
            "source_read.search_sources@1",
            "source_read.ask_papers@1",
        }
    )
    assert catalog.get("evidence-qa", "1").allowed_tools == frozenset(
        {
            "task_manage.find_tasks@1",
            "source_read.search_sources@1",
            "source_read.ask_papers@1",
            "research_read.list_evidence@1",
            "research_read.search_repositories@1",
            "research_read.get_artifacts@1",
            "research_read.get_artifact_version@1",
            "research_read.compare_artifact_versions@1",
            "report_manage.get_report@1",
            "report_manage.get_quality@1",
        }
    )
    assert catalog.get("research-discussion", "1").allowed_tools == frozenset(
        {
            "proposal.sync_research@1",
            "proposal.suggest_experiment@1",
            "proposal.research_results@1",
            "proposal.record_learning@1",
            "source_read.search_sources@1",
        }
    )
    assert "research_read.scout_papers@1" in catalog.get("literature-scout", "1").allowed_tools
    assert "report_manage.request_regeneration@1" in catalog.get("report-critic", "1").allowed_tools
    assert {skill.id for skill in catalog.all()} == {
        "task-workflow",
        "evidence-qa",
        "literature-scout",
        "research-design",
        "report-critic",
        "notebook-qa",
        "guided-tutor",
        "proposal-mentor",
        "research-discussion",
    }
    assert {skill.version for skill in catalog.all()} == {"1"}


@pytest.mark.asyncio
async def test_registry_validates_arguments_before_handler_call() -> None:
    from mo_api.agents.tools.contracts import AgentToolContext, AgentToolDefinition
    from mo_api.agents.tools.registry import AgentToolRegistry

    calls = 0

    async def handler(context: AgentToolContext, args: _GetTaskArgs):
        nonlocal calls
        calls += 1
        return AgentToolResult[_GetTaskData](
            ok=True,
            data=_GetTaskData(status="PLANNING"),
            task_id=args.task_id,
            evidence_ids=[],
        )

    registry = AgentToolRegistry()
    registry.register(
        AgentToolDefinition(
            name="task_manage.get_task",
            version="1",
            description="Read one task",
            args_model=_GetTaskArgs,
            data_model=_GetTaskData,
            risk="low",
            mutating=False,
            handler=handler,
        )
    )
    result = await registry.invoke(
        skill_id="task-workflow",
        skill_version="1",
        allowed_tools=frozenset({"task_manage.get_task@1"}),
        tool_name="task_manage.get_task",
        tool_version="1",
        context=AgentToolContext(
            conversation_id="conversation-1", turn_id="turn-1", call_id="call-1"
        ),
        arguments={"task_id": ""},
    )

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "INVALID_TOOL_ARGUMENTS"
    assert result.error.resolution
    assert calls == 0


@pytest.mark.asyncio
async def test_registry_rejects_tool_outside_skill_allowlist() -> None:
    from mo_api.agents.tools.contracts import AgentToolContext, AgentToolDefinition
    from mo_api.agents.tools.registry import AgentToolRegistry

    async def handler(context: AgentToolContext, args: _GetTaskArgs):
        return AgentToolResult[_GetTaskData](
            ok=True,
            data=_GetTaskData(status="PLANNING"),
            task_id=args.task_id,
            evidence_ids=[],
        )

    registry = AgentToolRegistry()
    registry.register(
        AgentToolDefinition(
            name="task_manage.get_task",
            version="1",
            description="Read one task",
            args_model=_GetTaskArgs,
            data_model=_GetTaskData,
            risk="low",
            mutating=False,
            handler=handler,
        )
    )
    result = await registry.invoke(
        skill_id="report-critic",
        skill_version="1",
        allowed_tools=frozenset(),
        tool_name="task_manage.get_task",
        tool_version="1",
        context=AgentToolContext(
            conversation_id="conversation-1", turn_id="turn-1", call_id="call-1"
        ),
        arguments={"task_id": "task-1"},
    )

    assert result.error is not None
    assert result.error.code == "TOOL_NOT_ALLOWED"


@pytest.mark.asyncio
async def test_registry_validates_handler_result_data() -> None:
    from mo_api.agents.tools.contracts import AgentToolContext, AgentToolDefinition
    from mo_api.agents.tools.registry import AgentToolRegistry

    async def handler(context: AgentToolContext, args: _GetTaskArgs):
        return AgentToolResult[dict](
            ok=True,
            data={"unexpected": True},
            task_id=args.task_id,
            evidence_ids=[],
        )

    registry = AgentToolRegistry()
    registry.register(
        AgentToolDefinition(
            name="task_manage.get_task",
            version="1",
            description="Read one task",
            args_model=_GetTaskArgs,
            data_model=_GetTaskData,
            risk="low",
            mutating=False,
            handler=handler,
        )
    )
    result = await registry.invoke(
        skill_id="task-workflow",
        skill_version="1",
        allowed_tools=frozenset({"task_manage.get_task@1"}),
        tool_name="task_manage.get_task",
        tool_version="1",
        context=AgentToolContext(
            conversation_id="conversation-1", turn_id="turn-1", call_id="call-1"
        ),
        arguments={"task_id": "task-1"},
    )

    assert result.error is not None
    assert result.error.code == "INVALID_TOOL_RESULT"


def test_tool_summary_redacts_secrets_paths_and_tracebacks() -> None:
    from mo_api.agents.tools.registry import sanitize_summary

    value = {
        "api_key": "secret-value",
        "token": "token-value",
        "path": r"D:\private\data.txt",
        "message": "Traceback (most recent call last): boom",
    }
    sanitized = sanitize_summary(value)
    rendered = str(sanitized)

    assert "secret-value" not in rendered
    assert "token-value" not in rendered
    assert r"D:\private" not in rendered
    assert "Traceback" not in rendered
    assert "[redacted]" in rendered


def test_tool_summary_preserves_public_urls_while_redacting_inline_credentials_and_paths() -> None:
    from mo_api.agents.tools.registry import sanitize_summary

    value = {
        "source_url": "https://example.org/papers/42?view=summary",
        "documentation_url": "https://example.org/docs/file:spec",
        "message": (
            "token=must-not-leak; "
            r"open D:\private\result.json and /srv/mo/private.json; "
            "credential sk-proj-abcdefghijk; "
            "cloud AKIA1234567890ABCDEF; "
            "session eyJheader.eyJpayload.signature; "
            r"network \\server\share\private.txt"
        ),
    }

    sanitized = sanitize_summary(value)
    rendered = str(sanitized)

    assert sanitized["source_url"] == "https://example.org/papers/42?view=summary"
    assert sanitized["documentation_url"] == "https://example.org/docs/file:spec"
    assert "must-not-leak" not in rendered
    assert "private" not in rendered
    assert "sk-proj-abcdefghijk" not in rendered
    assert "AKIA1234567890ABCDEF" not in rendered
    assert "eyJheader.eyJpayload.signature" not in rendered
    assert "server" not in rendered
    assert "share" not in rendered
    assert rendered.count("[redacted]") >= 7


@pytest.mark.parametrize(
    "unsafe_text",
    [
        r"open \\server\share\private.txt",
        "credential=supersecret",
        "https://user:pass@example.org/private/report",
        "https://user@example.org/private/report",
        "https://user%3Apass@example.org/private/report",
        "file:///etc/passwd",
        "file://server/share/private.txt",
        "//server/share/private.txt",
    ],
)
def test_tool_summary_redacts_each_network_path_and_credential_bypass(
    unsafe_text: str,
) -> None:
    from mo_api.agents.tools.registry import sanitize_summary

    sanitized = sanitize_summary(unsafe_text)

    assert sanitized == "[redacted]" or "[redacted]" in sanitized
    assert "supersecret" not in sanitized
    assert "user:pass" not in sanitized
    assert "user%3Apass" not in sanitized
    assert "server" not in sanitized
    assert "passwd" not in sanitized


def test_agent_tool_modules_do_not_import_forbidden_boundaries() -> None:
    tool_root = Path(__file__).parents[2] / "agents" / "tools"
    forbidden = {"mo_api.storage", "mo_api.adapters", "subprocess"}
    imports: set[str] = set()
    for path in tool_root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)

    assert not {
        name for name in imports if any(name.startswith(prefix) for prefix in forbidden)
    }


def test_section_key_survives_sanitize_summary() -> None:
    """Bare field name 'key' must not redact report section keys."""
    from mo_api.agents.tools.registry import sanitize_summary

    value = {
        "sections": [{"key": "method_comparison", "title": "方法对比"}],
        "section_keys": ["method_comparison", "conclusion"],
        "snapshot_version": 1,
    }
    sanitized = sanitize_summary(value)
    assert sanitized["sections"][0]["key"] == "method_comparison"
    assert sanitized["section_keys"][0] == "method_comparison"
    assert sanitized["snapshot_version"] == 1
