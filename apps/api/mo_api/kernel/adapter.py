"""Bridge between the legacy business runtime and the kernel (plan §3, phase 1.7).

``KernelTurnRuntime`` keeps ``AgentTurnRuntime``'s domain behaviour (skills, evidence gate,
approvals, notebook context) and routes its model traffic through kernel infrastructure:

- the request's tool array is checked against the turn's frozen tool-set hash (dsh: tools
  never change inside a session; a skill switch is the only sanctioned re-freeze),
- every request/response/usage is published on the hook bus, whose subscribers write the
  JSONL session log and cache telemetry,
- the profile for the turn's skill is resolved from YAML (phase 4),
- history uses append-only compaction instead of the window projection (phase 3).

Flows whose switch is off fall back to the unchanged legacy behaviour per turn.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..agents.runtime import SWITCH_SKILL_TOOL as SWITCH, AgentTurnRuntime
from .flags import Flow, flow_enabled
from .hooks import Event, HookBus

def _skill_flow() -> dict[str, Flow]:
    from .profiles.loader import flow_map

    return flow_map()  # type: ignore[return-value]


# skill id -> flow, from the YAML profiles (profiles/agents/*.yaml)
SKILL_FLOW: dict[str, Flow] = _skill_flow()


def tools_hash(tools: list[Any]) -> str:
    names = [f"{getattr(t, 'name', '')}@{getattr(t, 'version', '')}" for t in tools]
    return hashlib.sha256("\n".join(names).encode()).hexdigest()[:16]


def sticky_reasoning_mode(messages, requested: bool) -> bool:
    """Keep one thinking mode per conversation once it has assistant history.

    DeepSeek renders thinking and non-thinking histories differently (reasoning_content is kept or
    dropped), so flipping modes between turns re-bills the whole history as cache misses. The first
    model call of the conversation picks the mode (by skill); later calls follow it."""
    prior = [m for m in messages if isinstance(m, dict) and m.get("role") == "assistant"]
    if not prior:
        return requested
    return any((m.get("reasoning_content") or "").strip() for m in prior)


class KernelModelClient:
    """Wraps an ``AgentModelClient``; observes, never rewrites, the request."""

    def __init__(self, inner: Any, runtime: "KernelTurnRuntime") -> None:
        self.inner = inner
        self.runtime = runtime

    async def select_skill(self, messages, skills):
        return await self.inner.select_skill(messages, skills)

    @property
    def last_reasoning(self):
        return getattr(self.inner, "last_reasoning", None)

    async def complete(self, messages, tools, **kwargs):
        rt = self.runtime
        digest = tools_hash(tools)
        names = {getattr(t, "name", "") for t in tools}
        frozen = rt.turn_tool_hash
        # The only sanctioned re-freeze: a skill switch, after which switch_skill disappears.
        switched = rt.had_switch_tool and SWITCH not in names
        drift = frozen is not None and digest != frozen and not switched
        if frozen is None or switched:
            rt.turn_tool_hash = digest
        rt.had_switch_tool = SWITCH in names
        await rt.hooks.emit(Event("request/start", {
            "turn_id": rt.current_turn_id, "toolset_hash": digest, "tool_drift": drift,
            "messages": len(messages), "tool_choice": kwargs.get("tool_choice", "auto"),
            "prefix_hash": _prefix_hash(messages)}, rt.current_session_id))
        # An explicit user level is an explicit mode switch (dsh model/selection change); only the
        # per-skill auto default is pinned to the conversation's first mode.
        if ("need_reasoning" in kwargs and "thinking_level" not in kwargs
                and rt.kernel_active and flow_enabled("frozen_tools")):
            kwargs["need_reasoning"] = sticky_reasoning_mode(messages, kwargs["need_reasoning"])
        reply = await self.inner.complete(messages, tools, **kwargs)
        await rt.hooks.emit(Event("assistant/message", {
            "turn_id": rt.current_turn_id,
            "message": {"role": "assistant", "content": getattr(reply, "content", None),
                        "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments}
                                       for c in getattr(reply, "tool_calls", []) or []],
                        "reasoning": getattr(reply, "reasoning_content", None)}},
            rt.current_session_id))
        return reply


def _prefix_hash(messages: list[dict[str, Any]]) -> str:
    head = [m for m in messages if m.get("role") == "system"][:1]
    return hashlib.sha256(json.dumps(head, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


class KernelTurnRuntime(AgentTurnRuntime):
    def __init__(self, *args: Any, hooks: HookBus | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.hooks = hooks or default_hooks()
        self.legacy_model = self.model
        self.legacy_registry = self.registry
        self.turn_tool_hash: str | None = None
        self.had_switch_tool = False
        self.current_turn_id: str | None = None
        self.current_session_id: str | None = None
        self.kernel_active = False

    def _activate(self, turn_id: str) -> None:
        turn = self.repository.get_turn(turn_id)
        flow = SKILL_FLOW.get(turn.skill_id or "")
        # Unrouted turns pick a skill inside run(); the kernel follows the master switch then.
        self.kernel_active = flow_enabled(flow) if flow else flow_enabled("qa") or flow_enabled("report")
        self.current_turn_id = turn_id
        self.current_session_id = turn.conversation_id
        self.turn_tool_hash = None
        self.had_switch_tool = False
        self.model = KernelModelClient(self.legacy_model, self) if self.kernel_active else self.legacy_model
        self.registry = AuditedRegistry(self.legacy_registry, self) if self.kernel_active else self.legacy_registry

    def _profile_info(self, turn_id: str) -> dict[str, Any]:
        from .profiles.loader import get_profile

        profile = get_profile(self.repository.get_turn(turn_id).skill_id or "")
        if profile is None:
            return {"profile": None}
        return {"profile": profile.id, "flow": profile.flow, "sandbox_preset": profile.sandbox_preset,
                "approval_policy": profile.approval_policy, "model_hints": profile.model.model_dump()}

    # ---- frozen tools array (dsh: tools sit in the cached prefix; never vary them) --------
    def _wire_definitions(self, skill, visible, switched_skill):
        from ..agents.runtime import _FORCED_ONLY_SKILLS

        if not (self.kernel_active and flow_enabled("frozen_tools")) or skill.id in _FORCED_ONLY_SKILLS:
            return super()._wire_definitions(skill, visible, switched_skill)
        # Union of every routed skill's tools, lexicographic, identical across skills, steps and
        # turns. A call outside the current skill is re-routed by the runtime's owner-skill
        # switch (TOOL_NOT_ALLOWED -> _switch_skill_for), so agent.switch_skill is not needed.
        union = frozenset().union(*(s.allowed_tools for s in self.skills.all()
                                    if s.id not in _FORCED_ONLY_SKILLS))
        return sorted((t for t in self.registry.all() if t.qualified_name in union), key=lambda t: t.name)

    # ---- business-turn compaction (replaces history_window_start behind the flag) -------
    def _history_compactor(self):
        from .context.history import HistoryCompactor
        from .session.store import SessionStore

        if getattr(self, "_hc", None) is None:
            logger = next((h for h in self.hooks.handlers("*") if hasattr(h, "store")), None) \
                if hasattr(self.hooks, "handlers") else None
            self._hc = HistoryCompactor(self.hooks, getattr(logger, "store", None) or SessionStore())
        return self._hc

    def _compaction_on(self) -> bool:
        return self.kernel_active and flow_enabled("compaction")

    def _history_projection(self, db_messages, turn):
        if self._compaction_on():
            from ..memory.research import research_memory_rebuilt_history

            if not research_memory_rebuilt_history(turn.conversation_id):
                projected = self._history_compactor().projection(turn.conversation_id, db_messages, turn.user_message_id)
                if projected is not None:
                    return projected
        return super()._history_projection(db_messages, turn)

    async def _summarize(self, messages: list[dict[str, Any]]) -> str:
        # Raw completion: the business client wraps replies in the research-answer envelope
        # parser, which blanks a bare JSON/Markdown body as "unclassified" (memory extraction
        # JSON never reached apply_candidates). Use the gateway directly when available.
        gateway = getattr(self.legacy_model, "gateway", None)
        if gateway is not None and hasattr(gateway, "complete_recipe_with_tools"):
            turn = await gateway.complete_recipe_with_tools("agent.turn_fast", messages, tools=[],
                                                            tool_choice="none", retry_ambiguous=False)
            return getattr(turn, "content", None) or ""
        reply = await self.legacy_model.complete(messages, [], need_reasoning=False, long_context=True,
                                                 tool_choice="none")
        return getattr(reply, "content", None) or ""

    # ---- long-term memory (plan §3): frozen snapshot after the instructions; extraction --
    def _model_messages(self, turn, visible=None):
        messages = super()._model_messages(turn, visible) if visible is not None else super()._model_messages(turn)
        if not self._memory_on():
            return messages
        try:
            from ..memory.conversation import frozen_snapshot

            first = next((m.content for m in self._db_messages(turn.conversation_id)
                          if str(getattr(m.role, "value", m.role)) == "user"), None)
            snap = frozen_snapshot(turn.conversation_id, first)
        except Exception:  # noqa: BLE001 - memory never breaks a turn
            snap = ""
        if snap and messages:
            messages.insert(1, {"role": "system", "content": snap})
        return messages

    def _memory_on(self) -> bool:
        return self.kernel_active and flow_enabled("memory")

    async def _extract_memories(self, conversation_id: str, messages: list[Any]) -> None:
        from ..memory.conversation import extract

        try:
            results = await extract(messages, self._summarize, conversation_id=conversation_id)
        except Exception:  # noqa: BLE001
            return
        if results:
            await self.hooks.emit(Event("memory/extracted", {"ops": [r["op"] for r in results],
                                                            "ids": [r["item"]["id"] for r in results]},
                                        conversation_id))

    async def _maybe_extract_after_turn(self, turn_id: str) -> None:
        from ..memory.conversation import EXTRACT_WINDOW, should_extract

        if not self._memory_on():
            return

        try:
            turn = self.repository.get_turn(turn_id)
            db = self._db_messages(turn.conversation_id)
        except Exception:  # noqa: BLE001
            return
        if should_extract(db):
            await self._extract_memories(turn.conversation_id, db[-EXTRACT_WINDOW:])

    async def _maybe_compact_history(self, turn_id: str) -> None:
        if not self._compaction_on():
            return
        turn = self.repository.get_turn(turn_id)
        try:
            db = self._db_messages(turn.conversation_id)
        except Exception:  # noqa: BLE001 - repository without paging (fakes): nothing to compact
            return
        async def flush(span: list[Any]) -> None:  # memory flush before the span is summarized away
            if self._memory_on():
                await self._extract_memories(turn.conversation_id, span)

        await self._history_compactor().maybe_compact(turn.conversation_id, db, turn.user_message_id,
                                                      self._summarize, flush=flush)

    async def compact_now(self, conversation_id: str) -> dict[str, Any]:
        """Manual /compact (dsh /compact): same compactor, threshold skipped, last turn kept."""
        if not flow_enabled("compaction"):
            return {"ok": False, "reason": "disabled"}
        db = self._db_messages(conversation_id)
        hc = self._history_compactor()
        before = len(hc.history(conversation_id))

        async def flush(span: list[Any]) -> None:
            if flow_enabled("memory"):
                await self._extract_memories(conversation_id, span)

        ok = await hc.maybe_compact(conversation_id, db, None, self._summarize, flush=flush, force=True)
        items = hc.history(conversation_id)
        if not ok or len(items) == before:
            return {"ok": False, "reason": "nothing_to_compact" if not ok else "unchanged"}
        return {"ok": True, "compaction": items[-1]}

    # ---- mid-conversation memory refresh (prefix-cache safe) ---------------------------
    def _turn_model_state(self, turn, db_messages, turns):
        state = super()._turn_model_state(turn, db_messages, turns)
        if not self._memory_on():
            return state
        cached = self._frozen.get(turn.id)
        if cached is None or "mem_delta" in cached:
            return state
        try:
            text = self._memory_delta(turn, turns)
        except Exception:  # noqa: BLE001 - memory never breaks a turn
            text = ""
        blocks = list(cached.get("blocks") or [])
        if text:
            blocks.append(text)
        cached = {**cached, "blocks": blocks, "mem_delta": text}
        self._frozen[turn.id] = cached
        updater = getattr(self.repository, "update_turn_continuation", None)
        if callable(updater):
            try:
                updater(turn.id, {"model_context": cached})
            except Exception:  # noqa: BLE001
                pass
        return {**cached, "_stable": state.get("_stable")}

    def _memory_delta(self, turn, turns) -> str:
        """Memories saved since the conversation's snapshot froze, rendered once as a block
        frozen *on this turn* (before its user message). The head snapshot is never rewritten,
        and earlier turns' blocks replay byte-for-byte, so the cached prefix keeps growing."""
        from ..memory.conversation import delta_block, frozen_snapshot

        first = next((m.content for m in self._db_messages(turn.conversation_id)
                      if str(getattr(m.role, "value", m.role)) == "user"), None)
        snap = frozen_snapshot(turn.conversation_id, first)
        earlier = [((t.continuation or {}).get("model_context") or {}).get("mem_delta") or ""
                   for t in turns if t.id != turn.id]
        return delta_block(turn.conversation_id, snap, earlier)

    async def run(self, turn_id: str):
        self._activate(turn_id)
        if self.kernel_active:
            await self.hooks.emit(Event("session/start", {"turn_id": turn_id, "mode": "run",
                                                          **self._profile_info(turn_id)},
                                        self.current_session_id))
            await self._maybe_compact_history(turn_id)
        try:
            outcome = await super().run(turn_id)
        finally:
            self.model = self.legacy_model
            self.registry = self.legacy_registry
        if self.kernel_active:
            await self._maybe_extract_after_turn(turn_id)
            await self.hooks.emit(Event("session/end", {"turn_id": turn_id,
                                                        "status": getattr(outcome, "status", None)},
                                        self.current_session_id))
        return outcome

    async def resume(self, approval_id: str):
        approval = self.repository.get_approval(approval_id) if hasattr(self.repository, "get_approval") else None
        turn_id = getattr(approval, "turn_id", None)
        if turn_id:
            self._activate(turn_id)
        try:
            return await super().resume(approval_id)
        finally:
            self.model = self.legacy_model
            self.registry = self.legacy_registry


class AuditedRegistry:
    """Business tool registry seen through the kernel: every invoke emits tool/before and
    tool/after (log-only; business permissions/approvals stay in the legacy runtime)."""

    def __init__(self, inner: Any, runtime: "KernelTurnRuntime") -> None:
        self._inner = inner
        self._runtime = runtime

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def invoke(self, **kwargs: Any) -> Any:
        import time

        hooks, sid = self._runtime.hooks, self._runtime.current_session_id
        name = f"{kwargs.get('tool_name')}@{kwargs.get('tool_version')}"
        await hooks.emit(Event("tool/before", {"turn_id": self._runtime.current_turn_id, "tool": name,
                                               "skill": kwargs.get("skill_id"),
                                               "arguments": kwargs.get("arguments")}, sid))
        started = time.monotonic()
        result = await self._inner.invoke(**kwargs)
        error = getattr(result, "error", None)
        await hooks.emit(Event("tool/after", {"turn_id": self._runtime.current_turn_id, "tool": name,
                                              "ok": bool(getattr(result, "ok", False)),
                                              "error_code": getattr(error, "code", None),
                                              "ms": int((time.monotonic() - started) * 1000)}, sid))
        return result


_DEFAULT_HOOKS: HookBus | None = None


def default_hooks() -> HookBus:
    """Process-wide bus with the standard subscribers (JSONL log, telemetry) attached."""
    global _DEFAULT_HOOKS
    if _DEFAULT_HOOKS is None:
        _DEFAULT_HOOKS = HookBus()
        from .subscribers import attach_default_subscribers

        attach_default_subscribers(_DEFAULT_HOOKS)
    return _DEFAULT_HOOKS
