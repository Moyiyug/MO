"""Step/token/cost/wall-clock ceilings for one run."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .messages import Usage

# deepseek-flash list prices, USD per 1M tokens (api-docs.deepseek.com, read 2026-10-28).
FLASH_PRICES = {"peak": (0.30, 0.006, 1.20), "offpeak": (0.15, 0.003, 0.60)}


def estimate_cost(usage: Usage, *, window: str = "peak", prices=FLASH_PRICES) -> float:
    miss, hit, out = prices[window]
    miss_tokens = usage.cache_miss_tokens or max(0, usage.prompt_tokens - usage.cache_hit_tokens)
    return (miss_tokens * miss + usage.cache_hit_tokens * hit + usage.completion_tokens * out) / 1e6


@dataclass
class Limits:
    max_steps: int = 40
    max_tokens: int | None = None
    max_cost_usd: float | None = None
    wall_clock_s: float | None = None


@dataclass
class LimitTracker:
    limits: Limits
    steps: int = 0
    usage: Usage = Usage()
    started: float = field(default_factory=time.monotonic)

    def add(self, usage: Usage) -> None:
        self.steps += 1
        self.usage = self.usage + usage

    @property
    def cost(self) -> float:
        return estimate_cost(self.usage)

    def exceeded(self) -> str | None:
        lim = self.limits
        if self.steps >= lim.max_steps:
            return "max_steps"
        if lim.max_tokens is not None and self.usage.prompt_tokens + self.usage.completion_tokens >= lim.max_tokens:
            return "max_tokens"
        if lim.max_cost_usd is not None and self.cost >= lim.max_cost_usd:
            return "max_cost"
        if lim.wall_clock_s is not None and time.monotonic() - self.started >= lim.wall_clock_s:
            return "wall_clock"
        return None

    def near(self) -> bool:
        """One step before the step ceiling: ask for a final answer with tools off."""
        return self.steps >= self.limits.max_steps - 1
