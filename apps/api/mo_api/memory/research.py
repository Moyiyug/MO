"""Project-specific tutoring context and memory backed by the existing memory ledger."""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from ..services.notebook_mastery import MasteryService, concept_key
from ..storage.agent_tables import AgentTurnTable, ConversationMessageTable, ConversationTable, ProposalProjectTable
from ..storage.repro_memory_tables import MemoryAuditTable, MemoryItemTable
from .service import MemoryError_, MemoryService, _now, _row, get_memory_service, has_secret, is_ephemeral

_SOURCE_PREFIX = "research:"
_RECORD_ACTION = "research_record"
_CONTEXT_LABEL = "[本轮研究辅导]"
_MAX_MEMORY_ITEMS = 50
_STATUS_LABEL = {"introduced": "已讨论", "self_reported": "用户说已理解", "applied": "有一条应用记录", "review": "可以回顾"}
_PRESENTATION = re.compile(r"举例|例子|公式|推导|类比|结论|要点|文字|篇幅|讲解|图示|examples?|formula|explain|analog(?:y|ies)|concise", re.I)
_PREFERENCE = re.compile(
    r"(?:我(?:更|比较)?(?:偏好|喜欢|习惯|希望)|以后(?:都|请|用|先)|这个(?:项目|研究)(?:里|中)请|"
    r"i (?:prefer|would like)|from now on|please always)", re.I
)
_REVIEW = re.compile(r"不懂|没懂|不明白|不理解|没理解|分不清|困惑|容易混|didn.t understand|still (?:unclear|confused)", re.I)
_SELF_REPORTED = re.compile(r"我(?:已经|现在|终于)?(?:理解|明白|懂|弄清|掌握)|i (?:now )?(?:understand|get it)", re.I)
_TEACH_TOPIC = re.compile(r"(?:解释|讲解|理解|介绍|举例说说)[^。！？\n]{0,6}[「『“\"]([^」』”\"\n]{2,80})[」』”\"]")


def _tidy(content: str) -> str:
    return " ".join(content.split()).strip()


def _clean(content: str) -> str:
    result = _tidy(content)
    if not result or len(result) > 600:
        raise MemoryError_("BAD_CONTENT", "请输入 1 至 600 字的记忆内容。")
    if has_secret(result) or is_ephemeral(result):
        raise MemoryError_("SECRET", "这段内容含有凭据或临时信息，不能保存为记忆。")
    return result


def _project(session: Session, cid: str, *, lock: bool = False) -> ProposalProjectTable | None:
    statement = select(ProposalProjectTable).where(ProposalProjectTable.conversation_id == cid)
    row = session.exec(statement.with_for_update() if lock else statement).first()
    return row if row is not None and (row.state or {}).get("mode") == "discussion" else None


def is_research_discussion(cid: str, *, svc: MemoryService | None = None) -> bool:
    try:
        with Session((svc or get_memory_service()).engine) as session:
            return _project(session, cid) is not None
    except OperationalError:
        # Memory helpers are also used with a standalone memory database in tests.
        return False


class ResearchMemory:
    def __init__(self, svc: MemoryService | None = None) -> None:
        self.svc = svc or get_memory_service()

    @staticmethod
    def _start_write(session: Session, cid: str) -> ProposalProjectTable:
        if session.get_bind().dialect.name == "sqlite":
            session.exec(text("BEGIN IMMEDIATE"))
        row = _project(session, cid, lock=True)
        conv = session.get(ConversationTable, cid)
        if row is None or conv is None:
            raise MemoryError_("NOT_FOUND", "没有这个研究讨论。")
        if conv.status == "archived":
            raise MemoryError_("MEMORY_READ_ONLY", "这个开题已归档，记忆只可查看。")
        return row

    @staticmethod
    def _entries(session: Session, cid: str, *, active: bool = True) -> list[MemoryItemTable]:
        statement = select(MemoryItemTable).where(
            MemoryItemTable.scope == "notebook", MemoryItemTable.scope_id == cid,
            MemoryItemTable.source_ref.startswith(_SOURCE_PREFIX),
        )
        if active:
            statement = (statement.where(MemoryItemTable.status == "active")
                         .order_by(MemoryItemTable.updated_at.desc(), MemoryItemTable.id).limit(_MAX_MEMORY_ITEMS))
        return list(session.exec(statement).all())

    @staticmethod
    def _metadata(session: Session, rows: list[MemoryItemTable]) -> dict[str, dict[str, Any]]:
        if not rows:
            return {}
        statement = select(MemoryAuditTable).where(
            MemoryAuditTable.item_id.in_([row.id for row in rows]), MemoryAuditTable.action == _RECORD_ACTION,
        )
        metadata = {row.item_id: row.after or {} for row in session.exec(statement).all()}
        corrected = session.exec(select(MemoryAuditTable.item_id).where(
            MemoryAuditTable.item_id.in_(metadata), MemoryAuditTable.actor == "user",
            MemoryAuditTable.action.in_(("research_correction", "update")),
        )).all()
        for item_id in corrected:
            metadata[item_id] = {**metadata[item_id], "learning_status": None}
        return metadata

    @staticmethod
    def _item(row: MemoryItemTable, metadata: dict[str, Any]) -> dict[str, Any]:
        value = _row(row)
        return {**value, "revision": value["updated_at"], "concept": metadata.get("concept"),
                "learning_status": metadata.get("learning_status"), "source_message_id": metadata.get("message_id"),
                "related_question_id": metadata.get("question_id"), "research_version": metadata.get("research_version")}

    def _read_items(self, session: Session, cid: str) -> list[dict[str, Any]]:
        rows = self._entries(session, cid)
        metadata = self._metadata(session, rows)
        message_ids = {meta["message_id"] for meta in metadata.values() if meta.get("message_id")}
        live_messages = set(session.exec(select(ConversationMessageTable.id).where(
            ConversationMessageTable.conversation_id == cid, ConversationMessageTable.id.in_(message_ids),
        )).all()) if message_ids else set()
        return [
            self._item(row, metadata[row.id]) for row in rows if row.id in metadata
            and (metadata[row.id].get("message_id") is None or metadata[row.id]["message_id"] in live_messages)
        ]

    def items(self, cid: str) -> list[dict[str, Any]]:
        with Session(self.svc.engine) as session:
            if _project(session, cid) is None:
                raise MemoryError_("NOT_FOUND", "没有这个研究讨论。")
            return self._read_items(session, cid)

    def _create(self, session: Session, project: ProposalProjectTable, *, content: str, kind: str,
                source_ref: str, actor: str, message_id: str | None = None, question_id: str | None = None,
                status: str | None = None, concept: str | None = None) -> dict[str, Any] | None:
        rows = self._entries(session, project.conversation_id, active=False)
        if any(row.source_ref == source_ref for row in rows):
            # Deleted and corrected records still occupy their source. A later message is a new source.
            return None
        draft = (project.state or {}).get("research") or {}
        now = _now()
        metadata = {"message_id": message_id, "question_id": question_id,
                    "concept": concept, "learning_status": status, "research_version": draft.get("version")}
        row = MemoryItemTable(id=uuid.uuid4().hex[:12], scope="notebook", scope_id=project.conversation_id,
                              kind=kind, content=_clean(content), source_ref=source_ref, updated_at=now, created_at=now)
        if kind == "preference":
            for earlier in rows:
                if earlier.status == "active" and earlier.kind == "preference":
                    earlier.status, earlier.superseded_by, earlier.updated_at = "superseded", row.id, now
                    self.svc._audit(session, earlier.id, "supersede", actor, {"status": "active"}, {"superseded_by": row.id})
        session.add(row)
        self.svc._audit(session, row.id, _RECORD_ACTION, actor, None, metadata)
        session.commit()
        session.refresh(row)
        return self._item(row, metadata)

    def set_preference(self, cid: str, content: str) -> dict[str, Any]:
        content = _clean(content)
        with Session(self.svc.engine) as session:
            project = self._start_write(session, cid)
            row = session.exec(select(MemoryItemTable).where(
                MemoryItemTable.scope == "notebook", MemoryItemTable.scope_id == cid,
                MemoryItemTable.kind == "preference", MemoryItemTable.status == "active",
                MemoryItemTable.content == content, MemoryItemTable.source_ref.startswith(_SOURCE_PREFIX),
            )).first()
            if row is not None:
                return self._item(row, self._metadata(session, [row]).get(row.id, {}))
            item = self._create(session, project, content=content, kind="preference", actor="user",
                                source_ref=f"{_SOURCE_PREFIX}manual:{uuid.uuid4().hex}")
            assert item is not None
            return item

    def record_user_signal(self, cid: str, message_id: str, *, kind: str, quote: str,
                           concept: str | None = None) -> dict[str, Any] | None:
        if not self.svc.settings()["auto_extract"] or kind not in {"preference", "self_reported", "review", "applied"}:
            return None
        if not quote or len(quote) > 420 or (concept and len(concept) > 80):
            return None
        with Session(self.svc.engine) as session:
            project = self._start_write(session, cid)
            message = session.get(ConversationMessageTable, message_id)
            if message is None or message.role != "user" or message.conversation_id != cid:
                return None
            user_quote = _tidy(quote)
            if not user_quote or user_quote not in _tidy(message.content):
                return None
            if kind == "preference":
                if not (_PREFERENCE.search(user_quote) and _PRESENTATION.search(user_quote)):
                    return None
                newer_edit = max((row.updated_at for row in self._entries(session, cid, active=False)
                                  if row.kind == "preference"), default=None)
                posted_at = message.created_at
                if posted_at.tzinfo is None:
                    posted_at = posted_at.replace(tzinfo=timezone.utc)
                if newer_edit and newer_edit >= posted_at:
                    return None  # A delayed reply cannot replace a more recent preference or revocation.
            else:
                if not concept or not (key := concept_key(concept)) or key not in concept_key(user_quote):
                    return None
                if kind == "review" and not _REVIEW.search(user_quote):
                    return None
                if kind == "self_reported" and (_REVIEW.search(user_quote) or not _SELF_REPORTED.search(user_quote)):
                    return None
                if kind == "applied" and (len(user_quote) < 14 or _REVIEW.search(user_quote) or user_quote.endswith(("?", "？"))):
                    return None
            return self._create(session, project, content=user_quote, kind="preference" if kind == "preference" else "episode",
                                source_ref=f"{_SOURCE_PREFIX}user:{message_id}", actor="agent", message_id=message_id,
                                status=None if kind == "preference" else kind, concept=concept if kind != "preference" else None)

    def record_introduction(self, cid: str, question_id: str, reply_id: str) -> None:
        if not self.svc.settings()["auto_extract"]:
            return
        with Session(self.svc.engine) as session:
            project = self._start_write(session, cid)
            question = session.get(ConversationMessageTable, question_id)
            reply = session.get(ConversationMessageTable, reply_id)
            if (question is None or reply is None or question.conversation_id != cid or reply.conversation_id != cid
                    or question.role != "user" or reply.role != "assistant" or not question.turn_id or reply.turn_id != question.turn_id):
                return
            match = _TEACH_TOPIC.search(question.content)
            if not match or match[1].casefold() not in reply.content.casefold():
                return
            concept = _tidy(match[1])
            if not concept:
                return
            self._create(session, project, content=f"应用户提问讨论了「{concept}」。", kind="episode", actor="agent",
                         source_ref=f"{_SOURCE_PREFIX}reply:{reply_id}", message_id=reply_id,
                         question_id=question_id, status="introduced", concept=concept)

    def edit(self, cid: str, item_id: str, content: str, revision: str) -> dict[str, Any]:
        content = _clean(content)
        with Session(self.svc.engine) as session:
            self._start_write(session, cid)
            row, metadata = self._require_current(session, cid, item_id, revision)
            before = row.content
            row.content, row.updated_at = content, _now()
            metadata = {**metadata, "learning_status": None} if row.kind == "episode" else metadata
            self.svc._audit(session, row.id, "research_correction", "user", {"content": before}, {"content": content})
            session.add(row)
            session.commit()
            session.refresh(row)
            return self._item(row, metadata)

    def forget(self, cid: str, item_id: str, revision: str) -> None:
        with Session(self.svc.engine) as session:
            self._start_write(session, cid)
            row, _ = self._require_current(session, cid, item_id, revision)
            row.status, row.updated_at = "deleted", _now()
            session.add(row)
            self.svc._audit(session, row.id, "research_forget", "user", {"status": "active"}, {"status": "deleted"})
            session.commit()

    def _require_current(self, session: Session, cid: str, item_id: str, revision: str) -> tuple[MemoryItemTable, dict[str, Any]]:
        row = session.get(MemoryItemTable, item_id)
        if row is None or row.scope != "notebook" or row.scope_id != cid or not (row.source_ref or "").startswith(_SOURCE_PREFIX):
            raise MemoryError_("NOT_FOUND", "没有这条研究记忆。")
        if row.status != "active" or row.updated_at.isoformat() != revision:
            raise MemoryError_("MEMORY_CHANGED", "这条记忆刚刚更新了，请重新查看。")
        return row, self._metadata(session, [row]).get(row.id, {})

    def _global_preferences(self, session: Session) -> list[dict[str, Any]]:
        rows = list(session.exec(select(MemoryItemTable).where(
            MemoryItemTable.scope == "user", MemoryItemTable.kind == "preference", MemoryItemTable.status == "active",
        ).order_by(MemoryItemTable.updated_at.desc()).limit(30)).all())
        if not rows:
            return []
        confirmed = set(session.exec(select(MemoryAuditTable.item_id).where(
            MemoryAuditTable.item_id.in_([row.id for row in rows]), MemoryAuditTable.actor == "user",
        )).all())
        return [self._item(row, {}) for row in rows if row.id in confirmed and _PRESENTATION.search(row.content)][:2]

    def current_view(self, cid: str) -> dict[str, Any]:
        with Session(self.svc.engine) as session:
            if _project(session, cid) is None:
                raise MemoryError_("NOT_FOUND", "没有这个研究讨论。")
            items = self._read_items(session, cid)
            conv = session.get(ConversationTable, cid)
            concept_rows = self._concepts(session, cid, items, include_mastery=conv is not None and conv.status != "archived")
            enabled = self.svc.settings()["retrieval"]
            return {"enabled": enabled, "items": items, "concepts": concept_rows,
                    "used": self._latest_used(session, cid, items) if enabled else []}

    @staticmethod
    def _concepts(session: Session, cid: str, items: list[dict[str, Any]], *, include_mastery: bool) -> list[dict[str, Any]]:
        by_key: dict[str, dict[str, Any]] = {}
        for item in items:
            if item["concept"] and item["learning_status"]:
                by_key.setdefault(concept_key(item["concept"]), item)
        mastery = MasteryService(session).list(cid) if include_mastery else []
        for row in mastery:
            if row.attempts:
                by_key.setdefault(row.concept_key, {
                    "concept": row.term,
                    "learning_status": "review" if row.status == "review" else "introduced",
                    "source_message_id": None, "updated_at": row.last_seen.isoformat(),
                })
        return [{"concept": item["concept"], "learning_status": item["learning_status"],
                 "source_message_id": item.get("source_message_id"), "updated_at": item["updated_at"]}
                for item in by_key.values()][:12]

    def _latest_used(self, session: Session, cid: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        turns = session.exec(select(AgentTurnTable).where(AgentTurnTable.conversation_id == cid)
                             .order_by(AgentTurnTable.created_at.desc()).limit(4)).all()
        latest = None
        for turn in turns:
            latest = ((turn.continuation or {}).get("model_context") or {}).get("research_memory")
            if latest is not None:
                break
        if not isinstance(latest, list):
            return []
        by_id = {item["id"]: item for item in [*items, *self._global_preferences(session)]}
        used = []
        for entry in latest:
            if not isinstance(entry, dict):
                continue
            current = by_id.get(entry.get("id"))
            fresh = current is not None and current["revision"] == entry.get("revision")
            used.append({**entry, "stale": not fresh, "content": current["content"] if fresh else None})
        return used

    def context(self, cid: str, query: str) -> dict[str, Any] | None:
        with Session(self.svc.engine) as session:
            if _project(session, cid) is None:
                return None
            chosen: list[tuple[dict[str, Any], str]] = []
            if self.svc.settings()["retrieval"]:
                items = self._read_items(session, cid)
                preferences = [item for item in items if item["kind"] == "preference"][:1]
                chosen.extend((item, "本项目的解释偏好") for item in preferences)
                if not preferences:
                    chosen.extend((item, "用户确认的全局解释偏好") for item in self._global_preferences(session))
                latest_by_concept: dict[str, dict[str, Any]] = {}
                for item in items:
                    if item["kind"] == "episode":
                        latest_by_concept.setdefault(concept_key(item["concept"]) if item["concept"] else item["id"], item)
                candidates = [(self.svc._score(query, item["concept"] or item["content"]), item)
                              for item in latest_by_concept.values()]
                candidates.sort(key=lambda candidate: -candidate[0])
                chosen.extend((item, "与当前概念相关" if score >= 0.2 else "本项目的近期讨论")
                              for score, item in candidates[:3])
            used = [{"id": item["id"], "revision": item["revision"], "reason": reason} for item, reason in chosen]
            lines = [_CONTEXT_LABEL,
                     "围绕当前研究问题和本轮用户需要答复。要解释时用当前项目举例，必要时补定义和资料。"
                     "要比较时说明判断依据，只有用户想一起思考时才给一个可跳过的预测。用户想直接推进时进入方案讨论。"
                            "长期偏好仅来自下面列出的有效记忆；只用历史了解对话的内容，避免从历史重新推导已撤销的偏好。"
                     "一次作答或自述只是一条记录。遇到冲突以本轮用户、研究摘要与实际证据为准。缺来源的教学标为通用解释。"]
            if chosen:
                lines.append("本轮参考的学习记忆（用户可纠正，只按下列内容和用途参考）：")
                for item, reason in chosen:
                    status = _STATUS_LABEL.get(item["learning_status"], "记录")
                    lines.append(f"- {reason} · {status}: {json.dumps(item['content'][:340], ensure_ascii=False)}")
            return {"text": "\n".join(lines), "items": used}

    def rebuilt_history(self, cid: str) -> bool:
        with Session(self.svc.engine) as session:
            if _project(session, cid) is None:
                return False
            rows = self._entries(session, cid, active=False)
            if not rows:
                return False
            result = session.exec(select(MemoryAuditTable.id).where(
                MemoryAuditTable.item_id.in_([row.id for row in rows]),
                MemoryAuditTable.action.in_(("research_correction", "research_forget", "delete", "revert", "update")),
                MemoryAuditTable.actor == "user",
            )).first()
            return result is not None


def research_memory_context(cid: str, query: str) -> dict[str, Any] | None:
    return ResearchMemory().context(cid, query)


def research_memory_rebuilt_history(cid: str) -> bool:
    try:
        return ResearchMemory().rebuilt_history(cid)
    except OperationalError:
        return False


def record_learning_signal(cid: str, message_id: str, *, kind: str, quote: str,
                           concept: str | None = None) -> dict[str, Any] | None:
    try:
        return ResearchMemory().record_user_signal(cid, message_id, kind=kind, quote=quote, concept=concept)
    except MemoryError_:
        return None
    except OperationalError:
        logging.getLogger(__name__).debug("research learning record skipped", exc_info=True)
        return None


def record_research_preference(cid: str, message_id: str) -> dict[str, Any] | None:
    service = ResearchMemory()
    if not service.svc.settings()["auto_extract"]:
        return None
    with Session(service.svc.engine) as session:
        if _project(session, cid) is None:
            return None
        message = session.get(ConversationMessageTable, message_id)
        quote = next((piece for piece in re.split(r"(?<=[。！!?？\n])", message.content) if _PREFERENCE.search(piece)
                      and _PRESENTATION.search(piece)), "") if message is not None else ""
    return record_learning_signal(cid, message_id, kind="preference", quote=quote)


def record_teaching_reply(cid: str, user_message_id: str, assistant_message_id: str) -> None:
    try:
        ResearchMemory().record_introduction(cid, user_message_id, assistant_message_id)
    except MemoryError_:
        return
