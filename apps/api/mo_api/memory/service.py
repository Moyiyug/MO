"""Long-term memory (plan §3): memory_items + memory_audit, Mem0-style dedupe/update.

* ``remember`` is the single write path (agent, user, repro question cards, extraction):
  secrets are refused, a near-duplicate is a NOOP (touch), a close variant of the same
  kind/scope SUPERSEDES the old row (kept, status=superseded) — nothing is hard-deleted.
* every change writes a ``memory_audit`` row (before/after, actor).
* ``snapshot`` renders a deterministic block (sorted, fixed format, ~1.5k token cap) that
  is frozen per conversation so the cached prefix stays byte-stable (plan §3.2).
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from sqlmodel import Session, select

from ..storage.repro_memory_tables import MemoryAuditTable, MemoryItemTable

SCOPES = ("user", "notebook", "project")
KINDS = ("preference", "fact", "episode", "procedure")
SNAPSHOT_PREFIX = "[长期记忆快照] 以下是关于用户与当前项目的已知信息（可能过时；与用户当前说法冲突时以用户为准）：\n"
SNAPSHOT_TOKEN_CAP = 1500
DUP_SIM, UPDATE_SIM = 0.88, 0.55

_SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|xox[abp]-[\w-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}"
    r"|(?:api[_-]?key|token|secret|password|passwd|密码|密钥)\s*[:=：]\s*\S{6,})", re.I)


class MemoryError_(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def has_secret(text: str) -> bool:
    return bool(_SECRET.search(text or ""))


def _norm(text: str) -> str:
    return re.sub(r"[\s，。,.;；:：!！?？、\"'“”‘’()（）\[\]]+", "", (text or "").lower())


def _grams(text: str) -> set[str]:
    t = _norm(text)
    return {t[i:i + 2] for i in range(len(t) - 1)} or ({t} if t else set())


def similarity(a: str, b: str) -> float:
    ga, gb = _grams(a), _grams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def _tokens(text: str) -> int:
    cjk = sum(1 for ch in text if ord(ch) > 0x2E80)
    return cjk + (len(text) - cjk) // 4 + 1


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _row(r: MemoryItemTable) -> dict[str, Any]:
    return {"id": r.id, "scope": r.scope, "scope_id": r.scope_id, "kind": r.kind, "content": r.content,
            "source_ref": r.source_ref, "status": r.status, "superseded_by": r.superseded_by,
            "confidence": r.confidence, "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None}


@dataclass
class Result:
    op: str          # add | update | noop
    item: dict[str, Any]
    replaced: str | None = None


class MemoryService:
    def __init__(self, engine: Any = None, settings_path: Path | None = None) -> None:
        self._engine = engine
        self._settings_path = settings_path
        self._lock = threading.Lock()

    # ---- infra ---------------------------------------------------------------------
    @property
    def engine(self):
        if self._engine is None:
            from ..storage.db import get_engine

            self._engine = get_engine()
        return self._engine

    def _path(self) -> Path:
        if self._settings_path is None:
            from ..config import get_settings

            self._settings_path = Path(get_settings().runtime_dir) / "memory_settings.json"
        return self._settings_path

    def settings(self) -> dict[str, bool]:
        data = {"retrieval": True, "auto_extract": True, "confirm_user_scope": True}
        try:
            data.update({k: bool(v) for k, v in json.loads(self._path().read_text("utf-8")).items() if k in data})
        except (OSError, ValueError):
            pass
        return data

    def save_settings(self, **changes: bool | None) -> dict[str, bool]:
        data = self.settings()
        data.update({k: bool(v) for k, v in changes.items() if k in data and v is not None})
        path = self._path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), "utf-8")
        return data

    @staticmethod
    def _audit(s: Session, item_id: str, action: str, actor: str, before: dict | None, after: dict | None) -> None:
        s.add(MemoryAuditTable(id=uuid.uuid4().hex[:12], item_id=item_id, action=action, actor=actor,
                               before=before, after=after))

    # ---- writes --------------------------------------------------------------------
    def remember(self, content: str, *, scope: str = "user", scope_id: str | None = None, kind: str = "fact",
                 actor: str = "agent", source_ref: str | None = None, confidence: float = 1.0) -> Result:
        content = re.sub(r"\s+", " ", str(content or "")).strip()[:2000]
        if not content:
            raise MemoryError_("EMPTY", "记忆内容为空")
        if has_secret(content):
            raise MemoryError_("SECRET", "看起来包含密钥/密码，不能写入记忆")
        if scope not in SCOPES or kind not in KINDS:
            raise MemoryError_("BAD_SCOPE", f"scope/kind 不合法: {scope}/{kind}")
        if scope == "user":
            scope_id = None
        with self._lock, Session(self.engine) as s:
            rows = s.exec(select(MemoryItemTable).where(MemoryItemTable.scope == scope,
                                                        MemoryItemTable.scope_id == scope_id,
                                                        MemoryItemTable.status == "active")).all()
            best, sim = None, 0.0
            for r in rows:
                v = similarity(r.content, content)
                if v > sim:
                    best, sim = r, v
            if best is not None and sim >= DUP_SIM:
                best.updated_at = _now()
                s.add(best)
                s.commit()
                s.refresh(best)
                return Result("noop", _row(best))
            new = MemoryItemTable(id=uuid.uuid4().hex[:12], scope=scope, scope_id=scope_id, kind=kind,
                                  content=content, source_ref=source_ref, confidence=confidence)
            s.add(new)
            replaced = None
            if best is not None and sim >= UPDATE_SIM and best.kind == kind:
                before = _row(best)
                best.status, best.superseded_by, best.updated_at = "superseded", new.id, _now()
                s.add(best)
                replaced = best.id
                self._audit(s, best.id, "supersede", actor, {"content": before["content"]}, {"superseded_by": new.id})
            self._audit(s, new.id, "update" if replaced else "create", actor,
                        {"replaces": replaced} if replaced else None,
                        {"scope": scope, "kind": kind, "content": content})
            s.commit()
            s.refresh(new)
            return Result("update" if replaced else "add", _row(new), replaced)

    def edit(self, item_id: str, *, content: str | None = None, kind: str | None = None,
             actor: str = "user") -> dict[str, Any]:
        with self._lock, Session(self.engine) as s:
            r = s.get(MemoryItemTable, item_id)
            if r is None or r.status == "deleted":
                raise MemoryError_("NOT_FOUND", "记忆不存在")
            before = _row(r)
            if content is not None:
                content = re.sub(r"\s+", " ", content).strip()[:2000]
                if not content:
                    raise MemoryError_("EMPTY", "记忆内容为空")
                if has_secret(content):
                    raise MemoryError_("SECRET", "看起来包含密钥/密码，不能写入记忆")
                r.content = content
            if kind is not None:
                if kind not in KINDS:
                    raise MemoryError_("BAD_SCOPE", f"kind 不合法: {kind}")
                r.kind = kind
            r.updated_at = _now()
            s.add(r)
            self._audit(s, r.id, "update", actor, {"content": before["content"], "kind": before["kind"]},
                        {"content": r.content, "kind": r.kind})
            s.commit()
            s.refresh(r)
            return _row(r)

    def delete(self, item_id: str, *, actor: str = "user") -> None:
        with self._lock, Session(self.engine) as s:
            r = s.get(MemoryItemTable, item_id)
            if r is None or r.status == "deleted":
                raise MemoryError_("NOT_FOUND", "记忆不存在")
            before = r.status
            r.status, r.updated_at = "deleted", _now()
            s.add(r)
            self._audit(s, r.id, "delete", actor, {"status": before}, {"status": "deleted"})
            s.commit()

    def restore(self, item_id: str, *, actor: str = "user") -> dict[str, Any]:
        with self._lock, Session(self.engine) as s:
            r = s.get(MemoryItemTable, item_id)
            if r is None:
                raise MemoryError_("NOT_FOUND", "记忆不存在")
            r.status, r.updated_at = "active", _now()
            s.add(r)
            self._audit(s, r.id, "restore", actor, None, {"status": "active"})
            s.commit()
            s.refresh(r)
            return _row(r)

    # ---- proposals (user-scope extraction waits for the user's OK) ---------------------
    def propose(self, content: str, *, kind: str = "fact", source_ref: str | None = None,
                confidence: float = 0.8) -> Result:
        """Extractor candidate for the global (user) scope: stored as ``proposed`` — not in
        snapshots/search — until the user confirms it from the chat card."""
        content = re.sub(r"\s+", " ", str(content or "")).strip()[:2000]
        if not content:
            raise MemoryError_("EMPTY", "记忆内容为空")
        if has_secret(content):
            raise MemoryError_("SECRET", "看起来包含密钥/密码，不能写入记忆")
        kind = kind if kind in KINDS else "fact"
        with self._lock, Session(self.engine) as s:
            rows = s.exec(select(MemoryItemTable).where(MemoryItemTable.scope == "user",
                                                        MemoryItemTable.status.in_(("active", "proposed", "rejected")))).all()
            for r in rows:
                if similarity(r.content, content) >= DUP_SIM:
                    return Result("noop", _row(r))
            new = MemoryItemTable(id=uuid.uuid4().hex[:12], scope="user", scope_id=None, kind=kind,
                                  content=content, source_ref=source_ref, confidence=confidence, status="proposed")
            s.add(new)
            self._audit(s, new.id, "propose", "agent", None, {"scope": "user", "kind": kind, "content": content})
            s.commit()
            s.refresh(new)
            return Result("propose", _row(new))

    def confirm(self, item_id: str, *, content: str | None = None, actor: str = "user") -> Result:
        """Accept a proposal in place (same id); dedupe/supersede against active rows."""
        with self._lock, Session(self.engine) as s:
            r = s.get(MemoryItemTable, item_id)
            if r is None or r.status != "proposed":
                raise MemoryError_("NOT_FOUND", "这条待确认的记忆不存在或已处理")
            if content is not None:
                content = re.sub(r"\s+", " ", content).strip()[:2000]
                if not content:
                    raise MemoryError_("EMPTY", "记忆内容为空")
                if has_secret(content):
                    raise MemoryError_("SECRET", "看起来包含密钥/密码，不能写入记忆")
                r.content = content
            rows = s.exec(select(MemoryItemTable).where(MemoryItemTable.scope == "user",
                                                        MemoryItemTable.status == "active")).all()
            best, sim = None, 0.0
            for o in rows:
                v = similarity(o.content, r.content)
                if v > sim:
                    best, sim = o, v
            if best is not None and sim >= DUP_SIM:
                r.status, r.superseded_by, r.updated_at = "superseded", best.id, _now()
                s.add(r)
                self._audit(s, r.id, "confirm_duplicate", actor, None, {"duplicate_of": best.id})
                s.commit()
                s.refresh(best)
                return Result("noop", _row(best))
            replaced = None
            if best is not None and sim >= UPDATE_SIM and best.kind == r.kind:
                best.status, best.superseded_by, best.updated_at = "superseded", r.id, _now()
                s.add(best)
                replaced = best.id
                self._audit(s, best.id, "supersede", actor, {"content": best.content}, {"superseded_by": r.id})
            r.status, r.updated_at = "active", _now()
            s.add(r)
            self._audit(s, r.id, "confirm", actor, {"replaces": replaced} if replaced else None,
                        {"status": "active", "content": r.content})
            s.commit()
            s.refresh(r)
            return Result("update" if replaced else "add", _row(r), replaced)

    def reject(self, item_id: str, *, actor: str = "user") -> dict[str, Any]:
        with self._lock, Session(self.engine) as s:
            r = s.get(MemoryItemTable, item_id)
            if r is None or r.status != "proposed":
                raise MemoryError_("NOT_FOUND", "这条待确认的记忆不存在或已处理")
            r.status, r.updated_at = "rejected", _now()
            s.add(r)
            self._audit(s, r.id, "reject", actor, {"status": "proposed"}, {"status": "rejected"})
            s.commit()
            s.refresh(r)
            return _row(r)

    def revert(self, item_id: str, *, actor: str = "user") -> dict[str, Any]:
        """Undo an automatic write from the chat chip: the new row is deleted and the row it
        superseded (if any, read from the audit trail) becomes active again."""
        with self._lock, Session(self.engine) as s:
            r = s.get(MemoryItemTable, item_id)
            if r is None or r.status not in ("active", "proposed"):
                raise MemoryError_("NOT_FOUND", "记忆不存在或已撤销")
            audits = s.exec(select(MemoryAuditTable).where(MemoryAuditTable.item_id == item_id)).all()
            replaced = None
            for a in sorted(audits, key=lambda a: a.created_at):
                if a.action in ("update", "confirm") and isinstance(a.before, dict) and a.before.get("replaces"):
                    replaced = a.before["replaces"]
            before = r.status
            r.status, r.updated_at = "deleted", _now()
            s.add(r)
            self._audit(s, r.id, "revert", actor, {"status": before}, {"status": "deleted", "restored": replaced})
            restored = None
            if replaced:
                old = s.get(MemoryItemTable, replaced)
                if old is not None and old.status == "superseded" and old.superseded_by == item_id:
                    old.status, old.superseded_by, old.updated_at = "active", None, _now()
                    s.add(old)
                    self._audit(s, old.id, "restore", actor, {"status": "superseded"}, {"status": "active"})
                    restored = old.id
            s.commit()
            return {"ok": True, "deleted": item_id, "restored": restored}

    def conversation_items(self, conversation_id: str) -> list[dict[str, Any]]:
        """Every row this conversation's extractor wrote (any status), oldest first, with the
        op that created it and the content it replaced — feeds the chat chips/cards."""
        ref = f"conversation:{conversation_id}"
        with Session(self.engine) as s:
            rows = list(s.exec(select(MemoryItemTable).where(MemoryItemTable.source_ref == ref)).all())
            ids = [r.id for r in rows]
            audits = list(s.exec(select(MemoryAuditTable).where(MemoryAuditTable.item_id.in_(ids))).all()) if ids else []
            by_id = {r.id: r for r in s.exec(select(MemoryItemTable)).all()} if audits else {}
        out = []
        for r in sorted(rows, key=lambda r: (r.created_at, r.id)):
            mine = sorted((a for a in audits if a.item_id == r.id), key=lambda a: a.created_at)
            first = mine[0].action if mine else "create"
            replaced = next((a.before.get("replaces") for a in mine
                             if isinstance(a.before, dict) and a.before.get("replaces")), None)
            d = _row(r)
            d["op"] = {"propose": "propose", "update": "update"}.get(first, "add")
            d["replaced_id"] = replaced
            d["replaced_content"] = by_id[replaced].content if replaced and replaced in by_id else None
            out.append(d)
        return out

    # ---- reads ---------------------------------------------------------------------
    def list(self, *, scope: str | None = None, q: str | None = None, status: str = "active",
             limit: int = 200) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            stmt = select(MemoryItemTable)
            if status != "all":
                stmt = stmt.where(MemoryItemTable.status == status)
            if scope:
                stmt = stmt.where(MemoryItemTable.scope == scope)
            rows = list(s.exec(stmt).all())
        if q and q.strip():
            scored = [(self._score(q, r.content), r) for r in rows]
            rows = [r for v, r in sorted(scored, key=lambda x: (-x[0], x[1].id)) if v > 0]
        else:
            rows.sort(key=lambda r: (r.updated_at or r.created_at), reverse=True)
        return [_row(r) for r in rows[:limit]]

    def audit(self, item_id: str) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.exec(select(MemoryAuditTable).where(MemoryAuditTable.item_id == item_id)).all()
        return [{"action": a.action, "actor": a.actor, "before": a.before, "after": a.after,
                 "at": a.created_at.isoformat() if a.created_at else None}
                for a in sorted(rows, key=lambda a: a.created_at)]

    @staticmethod
    def _score(query: str, content: str) -> float:
        q, c = _norm(query), _norm(content)
        if not q:
            return 0.0
        if q in c:
            return 2.0 + len(q) / max(len(c), 1)
        gq = _grams(query)
        return len(gq & _grams(content)) / len(gq) if gq else 0.0

    def search(self, query: str, *, project_id: str | None = None, notebook_id: str | None = None,
               limit: int = 8) -> list[dict[str, Any]]:
        weights = {("project", project_id): 1.3, ("notebook", notebook_id): 1.15, ("user", None): 1.0}
        with Session(self.engine) as s:
            rows = s.exec(select(MemoryItemTable).where(MemoryItemTable.status == "active")).all()
        scored = []
        for r in rows:
            w = weights.get((r.scope, r.scope_id))
            if w is None:
                continue
            v = self._score(query, r.content) * w
            if v >= 0.2:
                scored.append((v, r))
        scored.sort(key=lambda x: (-x[0], x[1].id))
        return [_row(r) for _, r in scored[:limit]]

    def snapshot(self, *, project_id: str | None = None, notebook_id: str | None = None,
                 query: str | None = None) -> str:
        """Deterministic block: preferences first, then facts; relevance-picked if over the cap."""
        with Session(self.engine) as s:
            rows = [r for r in s.exec(select(MemoryItemTable).where(MemoryItemTable.status == "active")).all()
                    if r.scope == "user" or (r.scope == "project" and project_id and r.scope_id == project_id)
                    or (r.scope == "notebook" and notebook_id and r.scope_id == notebook_id)]
        if not rows:
            return ""
        if query:
            rows.sort(key=lambda r: (-self._score(query, r.content), r.id))
        picked, used = [], _tokens(SNAPSHOT_PREFIX)
        for r in rows:
            cost = _tokens(r.content) + 6
            if used + cost > SNAPSHOT_TOKEN_CAP:
                continue
            picked.append(r)
            used += cost
        order = {"preference": 0, "fact": 1, "procedure": 2, "episode": 3}
        label = {"preference": "偏好", "fact": "事实", "procedure": "做法", "episode": "经历"}
        scope_zh = {"user": "用户", "notebook": "笔记本", "project": "项目"}
        picked.sort(key=lambda r: (order.get(r.kind, 9), r.scope, r.id))
        return SNAPSHOT_PREFIX + "\n".join(
            f"- [{scope_zh.get(r.scope, r.scope)}·{label.get(r.kind, r.kind)}] {r.content}" for r in picked)

    # ---- extraction (Mem0: candidates → ADD/UPDATE/NOOP) -----------------------------
    def _suppressed(self, content: str, scope: str, scope_id: str | None) -> bool:
        """True when the user already said no to this memory in this scope: rejected a proposal
        or clicked 撤销 on the chip. Extractors must not re-propose / re-add it every turn."""
        with Session(self.engine) as s:
            q = select(MemoryItemTable).where(MemoryItemTable.scope == scope,
                                              MemoryItemTable.status.in_(("rejected", "deleted")))
            if scope != "user":
                q = q.where(MemoryItemTable.scope_id == scope_id)
            rows = [r for r in s.exec(q).all() if similarity(r.content, content) >= DUP_SIM]
            if not rows:
                return False
            if any(r.status == "rejected" for r in rows):
                return True
            ids = [r.id for r in rows]
            return s.exec(select(MemoryAuditTable).where(MemoryAuditTable.item_id.in_(ids),
                                                         MemoryAuditTable.action == "revert")).first() is not None

    def apply_candidates(self, candidates: Iterable[dict[str, Any]], *, default_scope: str = "user",
                         scope_id: str | None = None, source_ref: str | None = None,
                         confirm_user: bool = False) -> list[Result]:
        out: list[Result] = []
        for c in candidates:
            if not isinstance(c, dict):
                continue
            scope = c.get("scope") if c.get("scope") in SCOPES else default_scope
            scope = normalize_scope(str(c.get("content") or ""), scope)
            if is_ephemeral(str(c.get("content") or "")):
                continue
            try:
                if self._suppressed(re.sub(r"\s+", " ", str(c.get("content") or "")).strip(), scope,
                                    scope_id if scope != "user" else None):
                    continue
                if scope == "user" and confirm_user:
                    out.append(self.propose(str(c.get("content") or ""),
                                            kind=c.get("kind") if c.get("kind") in KINDS else "fact",
                                            source_ref=source_ref, confidence=float(c.get("confidence") or 0.8)))
                    continue
                out.append(self.remember(str(c.get("content") or ""), scope=scope,
                                         scope_id=scope_id if scope != "user" else None,
                                         kind=c.get("kind") if c.get("kind") in KINDS else "fact",
                                         actor="agent", source_ref=source_ref,
                                         confidence=float(c.get("confidence") or 0.8)))
            except (MemoryError_, ValueError, TypeError):
                continue
        return out


EXTRACT_INSTRUCTION = (
    "从以上对话中抽取值得长期记住的信息，只抽取对以后的对话有用、且用户明确表达或确认过的内容："
    "用户偏好（语言/详略/格式/硬件/系统/专业/导师要求）、项目事实（路径、版本、数据集位置、已确定的决定）、"
    "有效的做法。不要抽取寒暄、一次性的问题、模型自己的猜测、任何密钥/密码/token；"
    "也不要抽取只在本次对话/今天有效的一次性值：口令、暗号、验证码、临时密码/链接/令牌、取件码、会议号等。"
    "scope 规则：user=关于用户这个人，跨所有对话都成立（个人电脑/笔记本电脑/显卡/内存/操作系统等硬件环境、语言与格式偏好、研究方向、习惯）；"
    "notebook=只属于当前这个研究笔记本（本笔记本的主题、资料、结论）；project=当前代码项目（仓库路径、数据集目录、版本、已定的实现决定）。"
    "注意「笔记本电脑」是用户的硬件，归 user，不是 notebook。"
    "输出严格 JSON：{\"memories\":[{\"content\":\"一句中文陈述\",\"kind\":\"preference|fact|procedure|episode\","
    "\"scope\":\"user|notebook|project\",\"confidence\":0~1}]}，没有就输出 {\"memories\":[]}。最多 6 条。")


# one-time values: must never become long-term memory (prompt asks too; this is the hard guard)
_EPHEMERAL = re.compile(
    r"(口令|暗号|验证码|校验码|动态码|取件码|提货码|邀请码|会议号|会议密码|一次性|临时(密码|令牌|链接|token|口令|账号)"
    r"|本次对话(的)?(口令|暗号|密码|代码|编号)|今天的(口令|验证码|密码)|passphrase|one[- ]time|\botp\b|verification code)",
    re.I)
# personal-hardware words that the extractor sometimes files under notebook/project because of 「笔记本」
_PERSONAL_HW = re.compile(r"(笔记本电脑|手提电脑|个人电脑|台式机|我的电脑|用户的电脑|用户的(笔记本)?电脑|laptop|内存|显卡|显存|GPU|CPU|操作系统|macOS|Windows|Linux 系统)", re.I)
_PROJECT_HINT = re.compile(r"(目录|路径|仓库|repo|数据集|版本|分支|/|\.py|服务器|集群|节点)", re.I)


def is_ephemeral(content: str) -> bool:
    return bool(_EPHEMERAL.search(content or ""))


def normalize_scope(content: str, scope: str) -> str:
    """Laptop/hardware facts about the user are global even when the extractor says notebook/project.
    Lab servers / project paths stay where they are."""
    if scope in ("notebook", "project") and _PERSONAL_HW.search(content or "") and not _PROJECT_HINT.search(content or ""):
        return "user"
    return scope


def parse_candidates(text: str) -> list[dict[str, Any]]:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return []
    items = data.get("memories") if isinstance(data, dict) else None
    return [i for i in items if isinstance(i, dict) and i.get("content")][:6] if isinstance(items, list) else []


_SERVICE: MemoryService | None = None


def get_memory_service() -> MemoryService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = MemoryService()
    return _SERVICE
