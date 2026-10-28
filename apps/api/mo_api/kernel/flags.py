"""Feature flags for the agent kernel (read per call, so tests can monkeypatch env)."""

from __future__ import annotations

import os
from typing import Literal

Flow = Literal["proposal", "guided", "report", "qa", "repo", "compaction", "frozen_tools", "memory"]

_FLOW_ENV = {
    "proposal": "MO_KERNEL_PROPOSAL",
    "guided": "MO_KERNEL_GUIDED",
    "report": "MO_KERNEL_REPORT",
    "qa": "MO_KERNEL_QA",
    "repo": "MO_KERNEL_REPO",
    # not a flow: business-turn summary compaction (replaces history_window_start)
    "compaction": "MO_KERNEL_COMPACTION",
    # not a flow: one tools array (union of routed skills) for every step of a conversation
    "frozen_tools": "MO_KERNEL_FROZEN_TOOLS",
    # not a flow: long-term memory snapshot + automatic extraction in conversations
    "memory": "MO_KERNEL_MEMORY",
}
_ON = {"1", "on", "true", "yes"}
_OFF = {"0", "off", "false", "no", ""}


def kernel_mode() -> str:
    """``on`` (default) or ``off`` (legacy fallback via MO_AGENT_KERNEL=0)."""
    value = os.environ.get("MO_AGENT_KERNEL", "on").strip().lower()
    return "off" if value in _OFF - {""} else "on"


def kernel_enabled() -> bool:
    return kernel_mode() == "on"


def flow_enabled(flow: Flow) -> bool:
    """A flow runs on the kernel only when the master switch is on and the flow switch is
    not explicitly off (flow switches default to following the master switch)."""
    if not kernel_enabled():
        return False
    raw = os.environ.get(_FLOW_ENV[flow])
    if raw is None:
        return True
    return raw.strip().lower() not in _OFF
