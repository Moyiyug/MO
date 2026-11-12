"""Provider seam for the kernel loop.

``GatewayProvider`` adapts MO's ModelGateway (keeps DeepSeek cache telemetry and recipe
budgets); ``ScriptedProvider`` replays canned replies for offline tests and evals dry-runs.
"""

from __future__ import annotations

from typing import Any, Iterable, Protocol

from .messages import ProviderReply, ToolCall, Usage


class Provider(Protocol):
    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], *,
                       tool_choice: str = "auto", model: str | None = None,
                       thinking: bool = False) -> ProviderReply: ...


class ScriptedProvider:
    """Returns the next scripted reply; records every request for assertions."""

    def __init__(self, replies: Iterable[ProviderReply | Any]) -> None:
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []

    async def complete(self, messages, tools, *, tool_choice="auto", model=None, thinking=False):
        self.requests.append({"messages": messages, "tools": tools, "tool_choice": tool_choice})
        if not self.replies:
            return ProviderReply(content="(script exhausted)")
        reply = self.replies.pop(0)
        if callable(reply):
            reply = reply(messages)
        if hasattr(reply, "__await__"):
            reply = await reply
        return reply


class _ForwardSink(list):
    """Records usage for this call and still forwards it to an enclosing sink (budget ledgers)."""

    def __init__(self, outer: list | None) -> None:
        super().__init__()
        self.outer = outer

    def append(self, item) -> None:
        super().append(item)
        if self.outer is not None:
            self.outer.append(item)


def _usage(u: dict) -> Usage:
    hit = int(u.get("prompt_cache_hit_tokens") or 0)
    prompt = int(u.get("prompt_tokens") or 0)
    return Usage(prompt, int(u.get("completion_tokens") or 0), hit,
                 int(u.get("prompt_cache_miss_tokens") or max(0, prompt - hit)))


class GatewayProvider:
    def __init__(self, gateway: Any, *, recipe_fast: str = "agent.turn_fast",
                 recipe_thinking: str = "agent.turn_thinking") -> None:
        self.gateway = gateway
        self.recipe_fast = recipe_fast
        self.recipe_thinking = recipe_thinking

    async def complete(self, messages, tools, *, tool_choice="auto", model=None, thinking=False):
        from ..models.model import ModelToolDefinition

        defs = [ModelToolDefinition(name=t["function"]["name"], description=t["function"]["description"],
                                    parameters=t["function"]["parameters"]) for t in tools]
        from ..adapters.model_gateway.gateway import ModelCallError, _usage_sink, push_usage_sink, reset_usage_sink

        outer = _usage_sink.get()
        seen = _ForwardSink(outer)
        token = push_usage_sink(seen)
        try:
            turn = await self.gateway.complete_recipe_with_tools(
                self.recipe_thinking if thinking else self.recipe_fast, messages,
                tools=defs, tool_choice=tool_choice, retry_ambiguous=False)
        except ModelCallError as exc:
            if seen:
                exc.kernel_usage = sum((_usage(item) for item in seen), Usage())
            raise
        finally:
            reset_usage_sink(token)
        usage = getattr(turn, "usage", None)
        if not isinstance(usage, Usage):  # the gateway turn carries no usage; use the provider's
            usage = sum((_usage(u) for u in seen), Usage())
        return ProviderReply(
            content=turn.content,
            tool_calls=tuple(ToolCall(c.id, c.name, dict(c.arguments)) for c in turn.tool_calls),
            reasoning=getattr(turn, "reasoning_content", None),
            usage=usage if isinstance(usage, Usage) else Usage(),
        )
