"""Append-only compaction (dsh compaction-basic behaviour, reimplemented).

* Pressure is checked at the step boundary before the request is derived.
* Order: deterministic tool-result pruning of the compactable span first; summarize only
  if pressure remains.
* The system head is never inside the span; the recent tail (``retain_ratio`` of the
  usable window) is kept verbatim; an assistant tool-call and its results are never split.
* The summary replaces the span as one ``user`` message; nothing before it is edited, so
  the system prompt + tools prefix stays byte-identical for the cache.
* One transaction: ``compaction/start`` → ``compaction/summary`` → ``compaction/end``. The
  end event carries the full post-compaction surface so JSONL replay is exact. A summary
  built from a span that changed meanwhile, or that does not shrink it, is discarded.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

from ..hooks import Event, HookBus
from ..messages import Message

SUMMARY_PREFIX = "[会话压缩摘要] 以下是此前对话的摘要，后续对话以此为准：\n"
SUMMARY_INSTRUCTION = (
    "请把以上对话压缩成一份供你自己继续工作的结构化摘要。不要编造，不要寒暄；某节没有内容就写“无”。"
    "严格按下面的标题和顺序输出 Markdown：\n"
    "## 目标\n## 约束与用户偏好\n## 已确认的决定\n## 已完成\n## 待办\n"
    "## 关键事实（文件/路径/版本/数字，附出处）\n## 遇到的错误与处理（类别 → 修复 → 状态）\n"
    "## 用户已回答的问题（问题 → 答案，以后不要再问）\n## 未解决的问题\n"
    "如果已有一份较早的摘要，把它合并进来而不是丢掉。")
PRUNE_NOTE = "\n…[tool output pruned during compaction: {dropped} chars omitted]…\n"


def estimate_tokens(obj: Any) -> int:
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    # Mixed CJK/ASCII: ~1 token per CJK char, ~4 ASCII chars per token.
    cjk = sum(1 for ch in text if ord(ch) > 0x2E80)
    return cjk + (len(text) - cjk) // 4 + 1


@dataclass
class CompactionPolicy:
    # MO_COMPACTION_WINDOW: test-only override to exercise compaction on short sessions
    context_window: int = field(default_factory=lambda: int(os.environ.get("MO_COMPACTION_WINDOW") or 128_000))
    reserved_output: int = 8_192
    headroom_tokens: int = 16_384      # dsh default 65536 targets 1M windows; MO uses 128k
    threshold_ratio: float = 0.8
    retain_ratio: float = 0.16
    prune_threshold_chars: int = 8_192
    prune_head_chars: int = 4_096
    prune_tail_chars: int = 1_024
    retries: int = 1

    @property
    def usable(self) -> int:
        return self.context_window - self.reserved_output

    @property
    def threshold(self) -> int:
        return min(int(self.context_window * self.threshold_ratio), self.usable - self.headroom_tokens)

    @property
    def retain(self) -> int:
        return int(self.usable * self.retain_ratio)


class Compactor:
    def __init__(self, provider: Any, policy: CompactionPolicy | None = None) -> None:
        self.provider = provider
        self.policy = policy or CompactionPolicy()

    def pressure(self, session: Any) -> int:
        return estimate_tokens(session.request_messages()) + estimate_tokens(session.toolset.provider_tools())

    def select_range(self, messages: list[Message]) -> int:
        """Return ``cut``: messages[:cut] is compactable (0 = nothing)."""
        budget, cut = 0, len(messages)
        for index in range(len(messages) - 1, -1, -1):
            budget += estimate_tokens(messages[index].to_json())
            if budget >= self.policy.retain:
                cut = index + 1 if index + 1 < len(messages) else index
                break
        else:
            return 0
        # never start the tail on a tool result (would orphan it from its assistant call)
        while 0 < cut < len(messages) and messages[cut].role == "tool":
            cut -= 1
        return cut if cut >= 2 else 0

    def _prune(self, messages: list[Message], cut: int) -> int:
        p, pruned = self.policy, 0
        for index in range(cut):
            msg = messages[index]
            if msg.role == "tool" and msg.content and len(msg.content) > p.prune_threshold_chars:
                dropped = len(msg.content) - p.prune_head_chars - p.prune_tail_chars
                messages[index] = Message("tool", msg.content[:p.prune_head_chars] + PRUNE_NOTE.format(dropped=dropped)
                                          + msg.content[-p.prune_tail_chars:], tool_call_id=msg.tool_call_id)
                pruned += 1
        return pruned

    async def maybe_compact(self, session: Any, hooks: HookBus, *, force: bool = False) -> bool:
        before = self.pressure(session)
        if not force and before < self.policy.threshold:
            return False
        cut = self.select_range(session.messages)
        if cut == 0:
            return False
        await hooks.emit(Event("compaction/start", {"pressure": before, "threshold": self.policy.threshold,
                                                    "span": [0, cut]}, session.id))
        working = list(session.messages)
        snapshot = [m.to_json() for m in session.messages[:cut]]
        pruned = self._prune(working, cut)
        summary: Message | None = None
        error: str | None = None
        attempts = 0
        if force or self._pressure_of(session, working) >= self.policy.threshold:
            while attempts <= self.policy.retries and summary is None:
                attempts += 1
                try:
                    summary = await self._summarize(session, working[:cut])
                except Exception as exc:  # noqa: BLE001 - summary failure leaves history intact
                    error = f"{type(exc).__name__}: {exc}"
            if summary is not None and estimate_tokens(summary.content) >= sum(
                    estimate_tokens(m.to_json()) for m in working[:cut]):
                summary, error = None, "summary did not shrink the span"
        if [m.to_json() for m in session.messages[:cut]] != snapshot:
            summary, error = None, "span changed during summarization"
        if summary is not None:
            session.messages[:] = [summary, *working[cut:]]
            await hooks.emit(Event("compaction/summary", {"replaced": cut, "pruned": pruned,
                                                          "summary": summary.to_json()}, session.id))
        elif pruned:
            session.messages[:] = working
        changed = summary is not None or pruned > 0
        await hooks.emit(Event("compaction/end", {
            "ok": changed, "error": error, "pruned": pruned, "summarized": summary is not None,
            "pressure_after": self.pressure(session),
            "surface": [m.to_json() for m in session.messages] if changed else None}, session.id))
        return changed

    def _pressure_of(self, session: Any, messages: list[Message]) -> int:
        saved = session.messages
        try:
            session.messages = messages
            return self.pressure(session)
        finally:
            session.messages = saved

    async def _summarize(self, session: Any, span: list[Message]) -> Message:
        msgs = [{"role": "system", "content": session.system_prompt},
                *(m.to_provider(keep_reasoning=False) for m in span),
                {"role": "user", "content": SUMMARY_INSTRUCTION}]
        reply = await self.provider.complete(msgs, [], tool_choice="none")
        text = (reply.content or "").strip()
        if not text:
            raise ValueError("empty summary")
        return Message("user", SUMMARY_PREFIX + text)
