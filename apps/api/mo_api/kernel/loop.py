"""The agent loop: model -> tool calls -> results, until a final answer or a stop.

Design follows dsh's turn lifecycle (reimplemented): one request per step with a stable
prefix (system prompt + frozen tools + append-only history), read-only calls of one batch
run concurrently and the rest serially, every effect is published on the hook bus,
cancellation closes open tool calls so the transcript stays well-formed for resume, and
interjections are appended only at step boundaries.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from pydantic import ValidationError

from .control import Cancelled, TurnControl
from .hooks import Event, HookBus
from .limits import Limits, LimitTracker
from .messages import Message, ProviderReply, ToolCall, Usage
from .provider import Provider
from .session.model import AgentSession
from .tools.results import render, spill
from .tools.schema import ToolContext, ToolError, ToolSpec

# A gate decides whether one call may run; it returns None (allow) or a ToolError.
Gate = Callable[[AgentSession, ToolSpec, Any, ToolCall], Awaitable[ToolError | None]]

FINISH_NOTE = ("[runtime] Step budget is almost used up. Do not call tools; answer the user "
               "now with what you have and say what is left undone.")


@dataclass
class RunResult:
    text: str | None
    stop: str  # final | cancelled | limit:<kind> | error
    steps: int
    usage: Usage


class AgentLoop:
    def __init__(self, provider: Provider, session: AgentSession, *, hooks: HookBus | None = None,
                 control: TurnControl | None = None, limits: Limits | None = None,
                 gate: Gate | None = None, compactor: Any | None = None,
                 thinking: bool = False) -> None:
        self.provider = provider
        self.session = session
        self.hooks = hooks or HookBus()
        self.control = control or TurnControl()
        self.limits = limits or Limits()
        self.gate = gate
        self.compactor = compactor
        self.thinking = thinking
        # dsh-style doom-loop detection: (tool, canonical args) -> (consecutive failures, last error)
        self._failing: dict[str, tuple[int, str]] = {}
        self._run_key: str | None = None  # consecutive identical-call chain (dsh repeat-tool-reminder)
        self._run_len = 0
        self._infra, self._infra_msg = 0, ""

    async def _emit(self, type_: str, **payload: Any) -> None:
        await self.hooks.emit(Event(type_, payload, self.session.id))

    async def _append(self, message: Message, event: str) -> None:
        self.session.messages.append(message)
        await self._emit(event, message=message.to_json())

    async def run(self, user_text: str | None, *, budget: LimitTracker | None = None) -> RunResult:
        tracker = LimitTracker(self.limits)
        self.control.mark_busy()
        try:
            if user_text is not None:
                await self._append(Message("user", user_text), "user/message")
            return await self._steps(tracker, budget)
        except Cancelled as exc:
            await self._close_open_calls("cancelled")
            await self._emit("loop/cancel", reason=str(exc))
            return RunResult(None, "cancelled", tracker.steps, tracker.usage)
        finally:
            self.control.mark_idle()

    async def _steps(self, tracker: LimitTracker, budget: LimitTracker | None = None) -> RunResult:
        token = self.control.token
        while True:
            token.raise_if_cancelled()
            for text in self.control.drain_interjections():
                await self._append(Message("user", text), "user/message")
                await self._emit("loop/interject", text=text)
            if self.compactor is not None:
                await self.compactor.maybe_compact(self.session, self.hooks)
            stop = (budget.exceeded() if budget is not None else None) or tracker.exceeded()
            if stop is not None:
                await self._emit("loop/limit", kind=stop)
                return RunResult(None, f"limit:{stop}", tracker.steps, tracker.usage)
            tools_off = tracker.near() or (budget is not None and budget.near())
            messages = self.session.request_messages(keep_reasoning=self.thinking)
            if tools_off:
                messages.append({"role": "user", "content": FINISH_NOTE})
            await self._emit("request/start", step=tracker.steps, toolset_hash=self.session.toolset.hash)
            try:
                reply: ProviderReply = await token.race(self.provider.complete(
                    messages, self.session.toolset.provider_tools(),
                    tool_choice="none" if tools_off else "auto",
                    model=self.session.model, thinking=self.thinking))
            except Exception as exc:
                if isinstance(usage := getattr(exc, "kernel_usage", None), Usage):
                    await self._record_usage(usage, tracker, budget)
                raise
            await self._record_usage(reply.usage, tracker, budget)
            calls = () if tools_off else reply.tool_calls
            calls = tuple(c if c.id else ToolCall(uuid.uuid4().hex, c.name, c.arguments) for c in calls)
            await self._append(Message("assistant", reply.content, calls, reasoning=reply.reasoning),
                               "assistant/message")
            if not calls:
                return RunResult(reply.content, "final", tracker.steps, tracker.usage)
            await self._run_batch(list(calls))

    async def _record_usage(self, usage: Usage, tracker: LimitTracker, budget: LimitTracker | None) -> None:
        tracker.add(usage)
        if budget is not None:
            budget.add(usage)
        await self._emit("request/usage", step=tracker.steps, prompt=usage.prompt_tokens,
                         completion=usage.completion_tokens, cache_hit=usage.cache_hit_tokens,
                         cache_miss=usage.cache_miss_tokens)

    async def _run_batch(self, calls: list[ToolCall]) -> None:
        """Consecutive parallel-safe calls run together; others run alone, in order.
        Results are appended in the model's call order regardless of completion order."""
        index = 0
        while index < len(calls):
            spec = self.session.toolset.get(calls[index].name)
            if spec is not None and spec.parallel_safe:
                group = [calls[index]]
                while index + len(group) < len(calls):
                    nxt = self.session.toolset.get(calls[index + len(group)].name)
                    if nxt is None or not nxt.parallel_safe:
                        break
                    group.append(calls[index + len(group)])
                outputs = await asyncio.gather(*(self._execute(c) for c in group))
                for call, text in zip(group, outputs):
                    text = self._remind_repeat(call, text)
                    await self._append(Message("tool", text, tool_call_id=call.id), "tool/after")
                index += len(group)
            else:
                text = self._remind_repeat(calls[index], await self._execute(calls[index]))
                await self._append(Message("tool", text, tool_call_id=calls[index].id), "tool/after")
                index += 1
            self.control.token.raise_if_cancelled()

    async def _execute(self, call: ToolCall) -> str:
        spec = self.session.toolset.get(call.name)
        if spec is None:
            return render(ToolError("TOOL_NOT_FOUND", f"No tool named {call.name!r} in this session",
                                    resolution="Use one of the listed tools").to_payload())
        try:
            args = spec.args_model.model_validate(call.arguments)
        except ValidationError as exc:
            return render(ToolError("INVALID_TOOL_ARGUMENTS", _brief(exc),
                                    resolution="Fix the arguments to match the schema",
                                    retryable=True).to_payload())
        refusal = await self.hooks.veto(Event("tool/before", {"tool": call.name, "call_id": call.id,
                                                                "arguments": call.arguments}, self.session.id))
        if refusal:
            return render(ToolError("TOOL_REFUSED", refusal).to_payload())
        if self.gate is not None:
            denied = await self.control.token.race(self.gate(self.session, spec, args, call))
            if denied is not None:
                return render(denied.to_payload())
        ctx = ToolContext(self.session.id, call.id, self.session.workspace, self.session.services)
        if spec.effect == "exec" and self._infra >= 2:
            return self._skipped(spec, ctx, args, ToolError(
                "INFRA_BROKEN", f"The last {self._infra} command tools failed inside the runtime before any "
                f"process started ({self._infra_msg}); further commands will fail the same way and were not run.",
                resolution="Stop running commands. Tell the user the execution environment is broken, quoting "
                           "the error, and ask them (ask_user) to fix or restart it.").to_payload())
        key = _call_key(call.name, args)
        n, last = self._failing.get(key, (0, ""))
        if n >= REPEAT_FAIL_LIMIT:
            await self._emit("tool/repeat_refused", call_id=call.id, tool=call.name, failures=n)
            return self._skipped(spec, ctx, args, ToolError(
                "REPEATED_FAILING_CALL",
                f"{call.name} was already called {n} times with these exact arguments and failed the same way"
                + (f" (last error: {last})" if last else "") + "; it was not run again.",
                resolution="Change approach: read the error, change the command/arguments or use another tool, "
                           "or ask the user. Do not repeat the identical call.").to_payload())
        try:
            result = await self.control.token.race(asyncio.wait_for(spec.handler(ctx, args), spec.timeout_s))
            text = render(result)
        except Cancelled:
            raise
        except asyncio.TimeoutError:
            text = render(ToolError("TOOL_TIMEOUT", f"{call.name} exceeded {int(spec.timeout_s)} s",
                                    retryable=spec.effect == "read").to_payload())
        except ToolError as exc:
            text = render(exc.to_payload())
        except Exception as exc:  # noqa: BLE001
            text = render(infra_error(exc).to_payload())
        self._track(key, spec, text)
        model_text, path = spill(text, limit=spec.spill_chars, artifact_dir=self.session.artifact_dir,
                                 call_id=call.id)
        if path:
            await self._emit("tool/spill", call_id=call.id, path=path, chars=len(text))
        return model_text

    def _remind_repeat(self, call: ToolCall, text: str) -> str:
        """Soft, non-vetoing nudge when the model issues the same call (name + canonical
        arguments) several times in a row, success or not. Gentle at the first threshold,
        detailed after. Appended to the tool result, so the cached prefix is untouched."""
        if call.name in REPEAT_TRANSPARENT:
            return text
        key = _call_key(call.name, call.arguments)
        if key == self._run_key:
            self._run_len += 1
        else:
            self._run_key, self._run_len = key, 1
        n = self._run_len
        # failures already have the hard REPEATED_FAILING_CALL guard; nudge successful loops only
        if n not in REPEAT_REMIND_AT or _failure_signature(text) is not None:
            return text
        if n == REPEAT_REMIND_AT[0]:
            note = ("[reminder] You have made this exact tool call several times in a row. If the result "
                    "is not changing, try a different approach instead of repeating it.")
        else:
            args = key[len(call.name):]
            if len(args) > 400:
                args = args[:400] + f"…(+{len(args) - 400} chars)"
            note = (f"[reminder] Repeated identical call — tool: {call.name}; consecutive_calls: {n}; "
                    f"arguments: {args}. Repeating it again will give the same result. Change the "
                    "arguments, use another tool, or ask the user.")
        return f"{text}\n\n{note}"

    def _skipped(self, spec: ToolSpec, ctx: ToolContext, args: Any, payload: dict) -> str:
        """A refusal that never reached the handler: let the spec's wrapper count/record it
        (repro: REPEATED_CALL + a failed left-side step) or replace the payload."""
        if spec.skipped is not None:
            try:
                payload = spec.skipped(ctx, args, payload) or payload
            except Exception:  # noqa: BLE001 - bookkeeping must never break the loop
                pass
        return render(payload)

    def _track(self, key: str, spec: ToolSpec, text: str) -> None:
        err = _failure_signature(text)
        if err and err.startswith(INFRA_CODES):
            self._infra += 1
            # display text keeps the original (paths/ids intact); only the key is masked
            self._infra_msg = (_failure_text(text) or err)[:300]
            self._failing[key] = (REPEAT_FAIL_LIMIT, err)  # never retry an infra failure verbatim
            return
        if spec.effect == "exec":
            self._infra = 0
        if err is None:
            self._failing.pop(key, None)
            if spec.effect != "read":  # a successful write/exec may have changed the outcome
                self._failing.clear()
            return
        n, last = self._failing.get(key, (0, ""))
        # Only *identical* failures count; a different error means the world changed.
        self._failing[key] = (n + 1 if (n == 0 or last == err) else 1, err)

    async def _close_open_calls(self, why: str) -> None:
        for call_id in self.session.open_tool_calls():
            await self._append(Message("tool", render(ToolError("TOOL_CANCELLED", f"Not run: {why}").to_payload()),
                                       tool_call_id=call_id), "tool/after")


REPEAT_FAIL_LIMIT = 3
INFRA_CODES = ("TOOL_EXECUTION_FAILED", "SANDBOX_RUNNER_FAILED")


def infra_error(exc: BaseException) -> ToolError:
    """A handler crashed (not a command failure). Keep type, message and a short traceback:
    `str(NotImplementedError())` is '' and left the model and UI with nothing to go on."""
    import traceback

    frames = traceback.extract_tb(exc.__traceback__)[-3:]
    where = " <- ".join(f"{f.filename.rsplit('/', 1)[-1].rsplit(chr(92), 1)[-1]}:{f.lineno} {f.name}"
                        for f in reversed(frames))
    msg = str(exc) or "(no message)"
    return ToolError("TOOL_EXECUTION_FAILED",
                     f"[process not started / runtime error] {type(exc).__name__}: {msg}"[:400]
                     + (f" at {where}" if where else ""),
                     resolution="This is an infrastructure error, not a problem with your command: do not retry; "
                                "report it to the user.", retryable=False)


REPEAT_REMIND_AT = (3, 5, 8)
REPEAT_TRANSPARENT = frozenset({"todo", "todo_write", "ask_user"})


def _call_key(name: str, args: Any) -> str:
    import json

    try:
        data = args.model_dump()
    except Exception:  # noqa: BLE001
        data = args
    if isinstance(data, dict) and "description" in data:
        # display metadata only (dsh): rewording it must not split a repeat chain
        data = {k: v for k, v in data.items() if k != "description"}
    return name + json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)


def _failure_text(text: str) -> str | None:
    """Unmasked ``code: message`` of a failed result, for messages shown to the model/user."""
    import json

    try:
        data = json.loads(text)
    except Exception:  # noqa: BLE001
        return None
    if isinstance(data, dict) and data.get("ok") is False and isinstance(data.get("error"), dict):
        return f"{data['error'].get('code')}: {data['error'].get('message')}".strip()
    return None


def _failure_signature(text: str) -> str | None:
    """Error fingerprint of a rendered result, or None if it succeeded. Volatile bits (numbers,
    temp paths, durations) are masked so `took 1.2s` vs `took 1.3s` still counts as the same."""
    import json
    import re

    try:
        data = json.loads(text)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(data, dict):
        return None
    if data.get("ok") is False and isinstance(data.get("error"), dict):
        e = data["error"]
        raw = f"{e.get('code')}: {e.get('message')}"
    elif data.get("verified") is False or (isinstance(data.get("exit_code"), int) and data["exit_code"] != 0):
        raw = f"exit {data.get('exit_code')}: " + str(data.get("stderr_tail") or data.get("stderr") or "")[-300:]
    else:
        return None
    return re.sub(r"\d+(\.\d+)?", "#", raw.strip())[:300]


def _brief(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors()[:5]:
        loc = ".".join(str(p) for p in err.get("loc", ()))
        parts.append(f"{loc}: {err.get('msg')}")
    return "; ".join(parts)
