"""Per-turn tool-call hygiene, after dsh repeat-tool-reminder and Cline mistake-tracker.

The guard is rebuilt from the turn's recorded calls at every step, so it survives an
approval pause/resume and resets naturally on a new user message (a new turn).

- Signature: tool name + key-sorted JSON of the arguments (idempotency fields ignored).
  Refused calls count too: "a model hammering a denied call is exactly the loop worth breaking".
- Two refusals in a row, or the same signature failing three times: tools off, answer now.
  An identical call that already failed twice is refused before it runs.
- A call the user rejected is never proposed again with the same arguments in this turn.
- Same signature succeeded twice in a row: a factual reminder; a third identical call is
  refused without running.
- Budget: only *productive* calls (executed or sent for approval) use the turn's 6 useful
  calls; mistakes have their own small allowance; total proposals have a hard backstop.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..models.agent import AgentToolError, ToolCallStatus

USEFUL_CALL_BUDGET = 6
MISTAKE_STREAK_LIMIT = 2
SAME_FAILURE_LIMIT = 2  # an identical call that failed twice is refused before running
SAME_FAILURE_FORCE = 3  # ... and after a third identical failure tools are turned off
SAME_SUCCESS_LIMIT = 2

# Refusals raised before a tool ran: the model's mistake, not useful work.
MISTAKE_CODES = frozenset({
    "TOOL_NOT_FOUND",
    "INVALID_TOOL_ARGUMENTS",
    "TOOL_NOT_ALLOWED",
    "FULL_REGEN_NOT_AVAILABLE",
    "TASK_CHOICE_REQUIRED",
    "REGEN_RETRY_IDENTICAL",
    "REGEN_RETRY_NOT_USEFUL",
    "REGEN_RETRY_LIMIT",
    "REGEN_RETRY_NEEDS_EXPLANATION",
    "REPEATED_TOOL_CALL",
    "TOOL_NOT_AVAILABLE",
    "SKILL_SWITCH_UNAVAILABLE",
    "PLAN_REVIEW_REQUIRED",
    "USER_ASKED_TO_WAIT",
})
# Corrections that ask for the same call *with* something added (an explanation): they cost
# mistake budget but do not count toward the consecutive-mistake stop.
SOFT_MISTAKE_CODES = frozenset({"REGEN_RETRY_NEEDS_EXPLANATION"})
# Bookkeeping results that are neither useful work nor a mistake.
NEUTRAL_CODES = frozenset({"NOT_EXECUTED", "TOOL_CALL_LIMIT_REACHED"})
# Runtime bookkeeping tools (a skill handoff) are not useful work.
NEUTRAL_TOOLS = frozenset({"agent.switch_skill"})
_IGNORED_ARGS = frozenset({"idempotency_key"})


def signature(tool_name: str, arguments: dict[str, Any] | None) -> str:
    args = {k: v for k, v in (arguments or {}).items() if k not in _IGNORED_ARGS}
    return tool_name + ":" + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)


@dataclass
class TurnToolGuard:
    productive: int = 0
    mistakes: int = 0
    mistake_streak: int = 0
    streak_codes: list[str] = field(default_factory=list)
    failures: Counter = field(default_factory=Counter)
    last_success_sig: str | None = None
    success_streak: int = 0
    rejected_by_user: set = field(default_factory=set)
    completed_tools: set = field(default_factory=set)

    @classmethod
    def from_calls(cls, calls: Iterable[Any]) -> "TurnToolGuard":
        guard = cls()
        for call in sorted(calls, key=lambda c: getattr(c, "call_seq", 0)):
            guard.observe(call)
        return guard

    def observe(self, call: Any) -> None:
        status = getattr(call, "status", None)
        code = getattr(call, "error_code", None)
        sig = signature(call.tool_name, getattr(call, "arguments", None))
        if (
            status in (ToolCallStatus.PROPOSED, None)
            or code in NEUTRAL_CODES
            or call.tool_name in NEUTRAL_TOOLS
        ):
            return
        if status is ToolCallStatus.FAILED and code in MISTAKE_CODES:
            self.mistakes += 1
            self.failures[sig] += 1
            if code not in SOFT_MISTAKE_CODES:
                self.mistake_streak += 1
                self.streak_codes.append(code)
            self.last_success_sig, self.success_streak = None, 0
            return
        # Executed, waiting for approval, approved, user-rejected or a domain failure: useful work.
        self.productive += 1
        if status is ToolCallStatus.REJECTED:
            self.rejected_by_user.add(sig)
            # A rejection (with a comment, since a plain "No" ends the turn) is new user input:
            # like a new message in dsh, it starts a fresh useful budget for the adapted plan.
            self.productive = 0
        self.mistake_streak, self.streak_codes = 0, []
        if status is ToolCallStatus.FAILED:
            self.failures[sig] += 1
            self.last_success_sig, self.success_streak = None, 0
        elif status is ToolCallStatus.COMPLETED:
            self.completed_tools.add(call.tool_name)
            if sig == self.last_success_sig:
                self.success_streak += 1
            else:
                self.last_success_sig, self.success_streak = sig, 1

    # -- decisions -------------------------------------------------------------------------

    def force_answer(self) -> str | None:
        """A factual note when tools must be turned off for the next step."""
        if self.mistake_streak >= MISTAKE_STREAK_LIMIT:
            return (
                f"The last {self.mistake_streak} tool calls in this turn were refused "
                f"({', '.join(self.streak_codes)}). Tools are off for this step: tell the user in "
                "one or two short Chinese sentences what happened and give a feasible next step."
            )
        if any(n >= SAME_FAILURE_FORCE for n in self.failures.values()):
            return (
                "The same tool call has already failed three times in this turn. Tools are off for this "
                "step: explain in Chinese and give a feasible next step instead of retrying."
            )
        return None

    def reminder(self) -> str | None:
        if self.success_streak >= SAME_SUCCESS_LIMIT and self.last_success_sig:
            name = self.last_success_sig.split(":", 1)[0]
            return (
                f"You called {name} with identical arguments {self.success_streak} times in a row; "
                "its result is already above. Do not call it with these arguments again: use the "
                "result to answer, or choose a different action."
            )
        return None

    def check(self, tool_name: str, arguments: dict[str, Any] | None) -> AgentToolError | None:
        """Refuse, before running, a call this turn has already shown is going nowhere."""
        sig = signature(tool_name, arguments)
        if tool_name == "plan_manage.approve_plan" and "plan_manage.request_replan" in self.completed_tools:
            # Eval x01: "去掉一步重新规划" → request_replan, then the model approved its own new plan.
            return AgentToolError(
                code="PLAN_REVIEW_REQUIRED",
                message="The plan was re-planned in this turn; the user has not reviewed the new plan yet",
                resolution="Do not approve it yourself. Tell the user the new plan is ready on the task page "
                "and that they approve it there (or say 批准 in chat) after reviewing it",
                retryable=False,
            )
        if sig in self.rejected_by_user:
            return AgentToolError(
                code="REPEATED_TOOL_CALL",
                message=f"The user already rejected {tool_name} with these exact arguments in this turn",
                resolution="Do not propose it again. Follow the user's comment or ask what they want instead",
                retryable=False,
            )
        if sig == self.last_success_sig and self.success_streak >= SAME_SUCCESS_LIMIT:
            return AgentToolError(
                code="REPEATED_TOOL_CALL",
                message=f"{tool_name} already ran {self.success_streak} times with these exact arguments",
                resolution="Do not repeat it. Answer the user from the result above",
                retryable=False,
            )
        if self.failures[sig] >= SAME_FAILURE_LIMIT:
            return AgentToolError(
                code="REPEATED_TOOL_CALL",
                message=f"{tool_name} with these exact arguments already failed {self.failures[sig]} times",
                resolution="Do not repeat it. Explain to the user in Chinese and suggest a next step",
                retryable=False,
            )
        return None
