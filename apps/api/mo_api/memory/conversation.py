"""Memory ↔ conversations: frozen per-conversation snapshot + automatic extraction.

Snapshot (plan §3.2 cache rules): built once on a conversation's first kernel turn when
retrieval is on, written to ``<runtime>/memory_snapshots/<conversation>.txt`` and replayed
byte-identically on every later turn, so the cached prefix never moves. Deleting a memory
takes effect in new conversations (or after "刷新记忆快照").

Extraction (Mem0): a cheap no-tools model call over the recent window (and over the span
about to be compacted — "memory flush"), candidates applied with dedupe/supersede.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Awaitable, Callable

from .service import EXTRACT_INSTRUCTION, MemoryService, get_memory_service, parse_candidates

log = logging.getLogger(__name__)

Complete = Callable[[list[dict[str, Any]]], Awaitable[str]]
EXTRACT_EVERY_USER_TURNS = 3
EXTRACT_WINDOW = 10


def _dir() -> Path:
    from ..config import get_settings

    return Path(get_settings().runtime_dir) / "memory_snapshots"


def _safe(cid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", cid)[:120]


def frozen_snapshot(conversation_id: str, first_query: str | None, *, svc: MemoryService | None = None,
                    base: Path | None = None) -> str:
    from .research import is_research_discussion

    svc = svc or get_memory_service()
    if not svc.settings()["retrieval"] or is_research_discussion(conversation_id, svc=svc):
        return ""
    path = (base or _dir()) / f"{_safe(conversation_id)}.txt"
    try:
        return path.read_text("utf-8")
    except OSError:
        pass
    text = svc.snapshot(notebook_id=conversation_id, query=first_query)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")  # empty file = "nothing to inject", still frozen
    except OSError:
        log.debug("snapshot not persisted", exc_info=True)
    return text


def refresh_snapshot(conversation_id: str, *, base: Path | None = None) -> None:
    try:
        ((base or _dir()) / f"{_safe(conversation_id)}.txt").unlink()
    except OSError:
        pass


def _transcript(messages: list[Any]) -> list[dict[str, str]]:
    out = []
    for m in messages:
        role = str(getattr(getattr(m, "role", None), "value", getattr(m, "role", None)) or m.get("role"))
        text = getattr(m, "content", None) if not isinstance(m, dict) else m.get("content")
        if role not in ("user", "assistant") or not text:
            continue
        out.append({"role": role, "content": str(text)[:4000]})
    return out


async def extract(messages: list[Any], complete: Complete, *, conversation_id: str,
                  svc: MemoryService | None = None) -> list[dict[str, Any]]:
    """Run one extraction call; returns applied results as dicts (op, item)."""
    from .research import is_research_discussion

    svc = svc or get_memory_service()
    if not svc.settings()["auto_extract"] or is_research_discussion(conversation_id, svc=svc):
        return []
    convo = _transcript(messages)
    if not any(m["role"] == "user" for m in convo):
        return []
    known = svc.list(limit=40)
    known_txt = "\n".join(f"- {k['content']}" for k in known) or "（无）"
    prompt = [{"role": "system", "content": "你是记忆抽取器，只输出 JSON。"},
              *convo,
              {"role": "user", "content": f"已有记忆：\n{known_txt}\n\n{EXTRACT_INSTRUCTION}"
                                          "已有记忆里已经有的不要重复；若新信息修正了某条旧记忆，输出修正后的完整陈述。"}]
    try:
        text = await complete(prompt)
    except Exception:  # noqa: BLE001 - extraction never breaks a turn
        log.debug("memory extraction failed", exc_info=True)
        return []
    results = svc.apply_candidates(parse_candidates(text), default_scope="user", scope_id=conversation_id,
                                   source_ref=f"conversation:{conversation_id}",
                                   confirm_user=svc.settings().get("confirm_user_scope", True))
    return [{"op": r.op, "item": r.item, "replaced": r.replaced} for r in results]


def should_extract(db_messages: list[Any]) -> bool:
    users = sum(1 for m in db_messages
                if str(getattr(getattr(m, "role", None), "value", getattr(m, "role", None))) == "user")
    return users > 0 and users % EXTRACT_EVERY_USER_TURNS == 1 if EXTRACT_EVERY_USER_TURNS > 1 else users > 0


DELTA_PREFIX = "[记忆更新] 本对话中新确认/新记住的信息（补充上方长期记忆快照，冲突时以此为准）：\n"


def delta_block(conversation_id: str, snapshot: str, earlier: list[str], *,
                svc: MemoryService | None = None) -> str:
    """Active memories visible to this conversation that neither the frozen snapshot nor an
    earlier delta block mentions. Deterministic order (created_at, id)."""
    from .research import is_research_discussion

    svc = svc or get_memory_service()
    if not svc.settings()["retrieval"] or is_research_discussion(conversation_id, svc=svc):
        return ""
    seen = snapshot + "\n".join(earlier)
    rows = [r for r in svc.list(limit=500)
            if (r["scope"] == "user" or r.get("scope_id") == conversation_id) and r["content"] not in seen]
    if not rows:
        return ""
    rows.sort(key=lambda r: (r.get("created_at") or "", r["id"]))
    label = {"preference": "偏好", "fact": "事实", "procedure": "做法", "episode": "经历"}
    lines, used = [], 0
    for r in rows:
        used += len(r["content"])
        if used > 1500:
            break
        lines.append(f"- [{label.get(r['kind'], r['kind'])}] {r['content']}")
    return DELTA_PREFIX + "\n".join(lines) if lines else ""
