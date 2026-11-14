"""M15 completion audit for Agent architecture and public contracts."""

from __future__ import annotations

import ast
from pathlib import Path

from fastapi.routing import APIRoute

from mo_api.main import app
from mo_api.models.agent import AgentToolError


def test_agent_registry_is_complete_and_mutations_are_idempotent() -> None:
    from mo_api.agents.tools.domain_tools import build_agent_tool_registry

    class _Facade:
        async def invoke(self, action, arguments):  # pragma: no cover - schema only
            raise AssertionError("architecture audit must not execute handlers")

    tools = build_agent_tool_registry(_Facade()).all()
    assert len(tools) == 52
    assert len({tool.qualified_name for tool in tools}) == len(tools)
    # Research-discussion writes deduplicate with trusted call and user-turn context.
    assert {
        tool.qualified_name
        for tool in tools
        if tool.mutating and "idempotency_key" not in tool.args_model.model_fields
    } == {
        "proposal.sync_research@1",
        "proposal.suggest_experiment@1",
        "proposal.record_learning@1",
    }


def test_agent_layer_has_no_repository_adapter_or_shell_imports() -> None:
    root = Path(__file__).parents[2] / "agents"
    forbidden = ("mo_api.storage", "mo_api.adapters", "subprocess")
    violations: list[str] = []
    guarded_files = [
        *root.joinpath("tools").rglob("*.py"),
        *root.joinpath("skills").rglob("*.py"),
    ]
    for path in guarded_files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(name.startswith(forbidden) for name in names):
                violations.append(str(path.relative_to(root)))
    assert violations == []


def test_public_agent_errors_are_actionable() -> None:
    error = AgentToolError(
        code="FIXTURE",
        message="Fixture failure",
        resolution="Take the fixture recovery action",
        retryable=False,
    )
    assert error.resolution
    assert isinstance(error.retryable, bool)


def _iter_routes(routes):
    """Yield routes, including those wrapped by FastAPI >=0.137 included routers."""
    for route in routes:
        yield route
        original = getattr(route, "original_router", None)
        if original is not None:
            yield from _iter_routes(original.routes)


def test_conversation_api_has_exactly_ten_typed_operations() -> None:
    # FastAPI >=0.137 lazy-includes routers, so app.routes no longer flattens
    # every APIRoute. The public operation list is the OpenAPI document.
    http_methods = {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"}
    operations = {
        (method.upper(), path)
        for path, item in app.openapi()["paths"].items()
        if path.startswith("/api/conversations")
        for method in item
        if method.upper() in http_methods
    }
    # 8 core ops + POST /compact (manual compaction) + GET /memory-events (compaction dividers + memory chips)
    assert len(operations) == 10
    routes = [
        route
        for route in _iter_routes(app.routes)
        if isinstance(route, APIRoute) and route.path.startswith("/api/conversations")
    ]
    route_operations = {
        (method, route.path)
        for route in routes
        for method in route.methods
        if method != "HEAD"
    }
    assert route_operations == operations
    json_routes = [
        route
        for route in routes
        if "DELETE" not in route.methods and not route.path.endswith("/events")
    ]
    assert all(route.response_model is not None for route in json_routes)
    event_route = next(route for route in routes if route.path.endswith("/events"))
    assert event_route.response_class.__name__ == "EventSourceResponse"
