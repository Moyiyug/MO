"""Wrap legacy Agent domain tools as kernel ToolSpecs.

Successful results follow ``AgentToolRegistry.invoke``: validate ``data`` against the
definition's data model, then return ``sanitize_summary(model_dump)``. Failures raise
``ToolError`` with the same code, message, resolution, and retryable flag.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from ...agents.tools.contracts import AgentToolContext, AgentToolDefinition
from ...agents.tools.registry import AgentToolRegistry, sanitize_summary, timeout_for
from .registry import ToolCatalog
from .schema import Effect, ToolContext, ToolError, ToolSpec

_INVALID_RESULT = (
    "INVALID_TOOL_RESULT",
    "Tool output did not match the registered schema",
    "Fix the tool handler contract before retrying",
)
_EXECUTION_FAILED = (
    "TOOL_EXECUTION_FAILED",
    "The tool could not complete",
    "Inspect the task state and retry only when safe",
)


def wrap_definition(
    defn: AgentToolDefinition[Any, Any],
    *,
    conversation_id_key: str = "conversation_id",
) -> ToolSpec:
    async def handler(ctx: ToolContext, args: Any) -> Any:
        context = AgentToolContext(
            conversation_id=ctx.services.get(conversation_id_key, ""),
            turn_id=ctx.services.get("turn_id", ""),
            call_id=ctx.call_id,
            dependencies=ctx.services.get("dependencies"),
        )
        result = await defn.handler(context, args)
        if result.ok and result.data is not None:
            try:
                validated = defn.data_model.model_validate(result.data)
            except ValidationError:
                code, message, resolution = _INVALID_RESULT
                raise ToolError(code, message, resolution=resolution, retryable=False) from None
            result = result.model_copy(update={"data": validated})
        if result.ok:
            return sanitize_summary(result.model_dump(mode="json"))
        error = result.error
        if error is None:
            code, message, resolution = _EXECUTION_FAILED
            raise ToolError(code, message, resolution=resolution, retryable=False)
        raise ToolError(
            error.code,
            error.message,
            resolution=error.resolution,
            retryable=error.retryable,
        )

    effect: Effect
    if not defn.mutating:
        effect = "read"
    elif defn.risk == "high":
        effect = "cost"
    else:
        effect = "write"
    return ToolSpec(
        name=defn.name,
        description=defn.description,
        args_model=defn.args_model,
        handler=handler,
        effect=effect,
        timeout_s=timeout_for(defn),
    )


def catalog_from_registry(registry: AgentToolRegistry) -> ToolCatalog:
    return ToolCatalog(wrap_definition(defn) for defn in registry.all())
