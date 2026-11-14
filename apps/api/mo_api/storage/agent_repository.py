"""Durable repository for Agent conversations (PRD F-016/F-017)."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import exists, update
from sqlmodel import Session, select

from ..models.agent import (
    AgentApproval,
    AgentToolError,
    AgentToolCall,
    AgentTurn,
    ApprovalDecision,
    ApprovalStatus,
    Conversation,
    ConversationEvent,
    ConversationEventType,
    ConversationMessage,
    ConversationStatus,
    MessageRole,
    ToolCallStatus,
    TurnStatus,
)
from ..models.notebook import NotebookSettings
from ..services.notebook_lens import freeze_preference_snapshot
from .agent_tables import (
    AgentApprovalTable,
    AgentToolCallTable,
    AgentTurnTable,
    ConversationEventTable,
    ConversationMessageTable,
    ConversationTable,
    NotebookSettingsTable,
)


class MessageIdempotencyConflict(RuntimeError):
    """An idempotency key was reused with different message content."""


class ActiveTurnConflict(RuntimeError):
    """A conversation already has a non-terminal active turn."""


class ApprovalDecisionConflict(RuntimeError):
    """An approval was already resolved with another decision."""


class AgentRecordNotFound(LookupError):
    """A requested Agent record does not exist."""


@dataclass(frozen=True)
class AcceptedMessage:
    message: ConversationMessage
    turn: AgentTurn
    reused: bool = False


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def canonical_fingerprint(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _conversation(row: ConversationTable) -> Conversation:
    return Conversation(
        id=row.id,
        title=row.title,
        kind=getattr(row, "kind", None) or "notebook",
        status=ConversationStatus(row.status),
        last_message_seq=row.last_message_seq,
        last_event_seq=row.last_event_seq,
        active_turn_id=row.active_turn_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        archived_at=row.archived_at,
    )


def _message(row: ConversationMessageTable) -> ConversationMessage:
    return ConversationMessage(
        id=row.id,
        conversation_id=row.conversation_id,
        seq=row.seq,
        role=MessageRole(row.role),
        content=row.content,
        turn_id=row.turn_id,
        tool_call_id=row.tool_call_id,
        task_id=row.task_id,
        evidence_ids=list(row.evidence_ids or []),
        idempotency_key=row.idempotency_key,
        input_fingerprint=row.input_fingerprint,
        created_at=row.created_at,
        meta=dict(row.meta or {}),
    )


def _turn(row: AgentTurnTable) -> AgentTurn:
    return AgentTurn(
        id=row.id,
        conversation_id=row.conversation_id,
        user_message_id=row.user_message_id,
        status=TurnStatus(row.status),
        skill_id=row.skill_id,
        skill_version=row.skill_version,
        proposed_call_count=row.proposed_call_count,
        model_operation_status=row.model_operation_status,
        continuation=dict(row.continuation or {}),
        error_code=row.error_code,
        created_at=row.created_at,
        updated_at=row.updated_at,
        completed_at=row.completed_at,
    )


def _tool_call(row: AgentToolCallTable) -> AgentToolCall:
    return AgentToolCall(
        id=row.id,
        conversation_id=row.conversation_id,
        turn_id=row.turn_id,
        call_seq=row.call_seq,
        skill_id=row.skill_id,
        skill_version=row.skill_version,
        tool_name=row.tool_name,
        tool_version=row.tool_version,
        arguments=dict(row.arguments or {}),
        input_fingerprint=row.input_fingerprint,
        status=ToolCallStatus(row.status),
        result_summary=dict(row.result_summary or {}),
        task_id=row.task_id,
        evidence_ids=list(row.evidence_ids or []),
        latency_ms=row.latency_ms,
        approval_id=row.approval_id,
        error_code=row.error_code,
        idempotency_key=row.idempotency_key,
        created_at=row.created_at,
        updated_at=row.updated_at,
        completed_at=row.completed_at,
    )


def _approval(row: AgentApprovalTable) -> AgentApproval:
    return AgentApproval(
        id=row.id,
        conversation_id=row.conversation_id,
        turn_id=row.turn_id,
        tool_call_id=row.tool_call_id,
        status=ApprovalStatus(row.status),
        reason=row.reason,
        impact=row.impact,
        required_action=row.required_action,
        risk=row.risk,
        created_at=row.created_at,
        resolved_at=row.resolved_at,
    )


def _event(row: ConversationEventTable) -> ConversationEvent:
    return ConversationEvent(
        id=row.id,
        conversation_id=row.conversation_id,
        seq=row.seq,
        event_type=ConversationEventType(row.event_type),
        payload=dict(row.payload or {}),
        created_at=row.created_at,
    )


class AgentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_conversation(
        self,
        *,
        title: str | None = None,
        initial_settings: NotebookSettings | None = None,
    ) -> Conversation:
        """Create a conversation. Omitting settings keeps the legacy no-row fixture.

        Production creates pass ``initial_settings`` and commit it in this same transaction.
        """

        now = _utcnow()
        row = ConversationTable(
            id=uuid.uuid4().hex,
            title=title,
            status=ConversationStatus.IDLE.value,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        if initial_settings is not None:
            self.session.add(
                NotebookSettingsTable(
                    conversation_id=row.id,
                    settings=initial_settings.model_dump(mode="json"),
                    revision=1,
                    updated_at=now,
                )
            )
        self.session.commit()
        self.session.refresh(row)
        return _conversation(row)

    def get_conversation(self, conversation_id: str) -> Conversation:
        row = self.session.get(ConversationTable, conversation_id)
        if row is None:
            raise AgentRecordNotFound(conversation_id)
        return _conversation(row)

    def page_conversations(
        self,
        *,
        limit: int,
        cursor: str | None = None,
    ) -> tuple[list[Conversation], str | None]:
        offset = int(cursor) if cursor else 0
        rows = self.session.exec(
            select(ConversationTable)
            .where(ConversationTable.status != ConversationStatus.ARCHIVED.value)
            .order_by(ConversationTable.created_at.desc(), ConversationTable.id.desc())
            .offset(offset)
            .limit(limit + 1)
        ).all()
        has_more = len(rows) > limit
        items = rows[:limit]
        next_cursor = str(offset + limit) if has_more else None
        return [_conversation(row) for row in items], next_cursor

    def archive_conversation(self, conversation_id: str) -> Conversation:
        now = _utcnow()
        result = self.session.exec(
            update(ConversationTable)
            .where(ConversationTable.id == conversation_id)
            .where(ConversationTable.active_turn_id.is_(None))
            .where(ConversationTable.status != ConversationStatus.ARCHIVED.value)
            .values(status=ConversationStatus.ARCHIVED.value, archived_at=now, updated_at=now)
        )
        if result.rowcount != 1:
            self.session.rollback()
            conversation = self.get_conversation(conversation_id)
            if conversation.status == ConversationStatus.ARCHIVED:
                return conversation
            raise ActiveTurnConflict(conversation_id)
        self.session.commit()
        return self.get_conversation(conversation_id)

    def accept_user_message(
        self,
        conversation_id: str,
        *,
        content: str,
        idempotency_key: str,
        preferred_skill_id: str | None = None,
        bound_task_id: str | None = None,
    ) -> AcceptedMessage:
        fingerprint = canonical_fingerprint(
            {
                "content": content,
                "preferred_skill_id": preferred_skill_id,
                "bound_task_id": bound_task_id,
            }
        )
        existing = self.session.exec(
            select(ConversationMessageTable)
            .where(ConversationMessageTable.conversation_id == conversation_id)
            .where(ConversationMessageTable.idempotency_key == idempotency_key)
        ).first()
        if existing is not None:
            if existing.input_fingerprint != fingerprint:
                raise MessageIdempotencyConflict(idempotency_key)
            turn_row = self.session.exec(
                select(AgentTurnTable).where(
                    AgentTurnTable.user_message_id == existing.id
                )
            ).one()
            return AcceptedMessage(
                message=_message(existing), turn=_turn(turn_row), reused=True
            )

        conversation = self.session.get(ConversationTable, conversation_id)
        if conversation is None:
            raise AgentRecordNotFound(conversation_id)
        if conversation.status == ConversationStatus.ARCHIVED.value:
            raise ActiveTurnConflict(conversation_id)
        if conversation.active_turn_id is not None:
            raise ActiveTurnConflict(conversation_id)

        now = _utcnow()
        message_id = uuid.uuid4().hex
        turn_id = uuid.uuid4().hex
        next_seq = conversation.last_message_seq + 1
        message_row = ConversationMessageTable(
            id=message_id,
            conversation_id=conversation_id,
            seq=next_seq,
            role=MessageRole.USER.value,
            content=content,
            turn_id=turn_id,
            idempotency_key=idempotency_key,
            input_fingerprint=fingerprint,
            created_at=now,
        )
        continuation: dict = {
            "preference_snapshot": (None if conversation.kind == "proposal"
                                    else freeze_preference_snapshot(self.session, conversation_id)),
        }
        if bound_task_id:
            continuation["bound_task_id"] = bound_task_id
        turn_row = AgentTurnTable(
            id=turn_id,
            conversation_id=conversation_id,
            user_message_id=message_id,
            status=TurnStatus.ACCEPTED.value,
            skill_id=preferred_skill_id,
            skill_version="1" if preferred_skill_id else None,
            continuation=continuation,
            created_at=now,
            updated_at=now,
        )
        result = self.session.exec(
            update(ConversationTable)
            .where(ConversationTable.id == conversation_id)
            .where(ConversationTable.active_turn_id.is_(None))
            .where(ConversationTable.status != ConversationStatus.ARCHIVED.value)
            .values(
                active_turn_id=turn_id,
                status=ConversationStatus.RESPONDING.value,
                last_message_seq=next_seq,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            self.session.rollback()
            raise ActiveTurnConflict(conversation_id)
        self.session.add(message_row)
        self.session.add(turn_row)
        self.session.commit()
        self.session.refresh(message_row)
        self.session.refresh(turn_row)
        return AcceptedMessage(message=_message(message_row), turn=_turn(turn_row))

    def finish_turn(self, turn_id: str, *, status: TurnStatus) -> AgentTurn:
        row = self.session.get(AgentTurnTable, turn_id)
        if row is None:
            raise AgentRecordNotFound(turn_id)
        now = _utcnow()
        row.status = status.value
        row.updated_at = now
        if status in {TurnStatus.COMPLETED, TurnStatus.FAILED}:
            row.completed_at = now
        conversation_status = (
            ConversationStatus.FAILED
            if status == TurnStatus.FAILED
            else ConversationStatus.IDLE
        )
        self.session.exec(
            update(ConversationTable)
            .where(ConversationTable.id == row.conversation_id)
            .where(ConversationTable.active_turn_id == turn_id)
            .values(
                active_turn_id=None,
                status=conversation_status.value,
                updated_at=now,
            )
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _turn(row)

    def append_event(
        self,
        conversation_id: str,
        event_type: ConversationEventType,
        payload: dict[str, Any],
    ) -> ConversationEvent:
        conversation = self.session.get(ConversationTable, conversation_id)
        if conversation is None:
            raise AgentRecordNotFound(conversation_id)
        next_seq = conversation.last_event_seq + 1
        row = ConversationEventTable(
            id=uuid.uuid4().hex,
            conversation_id=conversation_id,
            seq=next_seq,
            event_type=event_type.value,
            payload=payload,
        )
        conversation.last_event_seq = next_seq
        conversation.updated_at = _utcnow()
        self.session.add(row)
        self.session.add(conversation)
        self.session.commit()
        self.session.refresh(row)
        return _event(row)

    def list_events_since(
        self, conversation_id: str, since: int
    ) -> list[ConversationEvent]:
        rows = self.session.exec(
            select(ConversationEventTable)
            .where(ConversationEventTable.conversation_id == conversation_id)
            .where(ConversationEventTable.seq > since)
            .order_by(ConversationEventTable.seq.asc())
        ).all()
        return [_event(row) for row in rows]

    def record_tool_call(
        self,
        *,
        turn_id: str,
        skill_id: str,
        skill_version: str,
        tool_name: str,
        tool_version: str,
        arguments: dict[str, Any],
        idempotency_key: str,
    ) -> AgentToolCall:
        turn = self.session.get(AgentTurnTable, turn_id)
        if turn is None:
            raise AgentRecordNotFound(turn_id)
        existing = self.session.exec(
            select(AgentToolCallTable)
            .where(AgentToolCallTable.turn_id == turn_id)
            .where(AgentToolCallTable.idempotency_key == idempotency_key)
        ).first()
        fingerprint = canonical_fingerprint(arguments)
        if existing is not None:
            if existing.input_fingerprint != fingerprint:
                raise MessageIdempotencyConflict(idempotency_key)
            return _tool_call(existing)
        next_seq = turn.proposed_call_count + 1
        now = _utcnow()
        row = AgentToolCallTable(
            id=uuid.uuid4().hex,
            conversation_id=turn.conversation_id,
            turn_id=turn_id,
            call_seq=next_seq,
            skill_id=skill_id,
            skill_version=skill_version,
            tool_name=tool_name,
            tool_version=tool_version,
            arguments=arguments,
            input_fingerprint=fingerprint,
            status=ToolCallStatus.PROPOSED.value,
            idempotency_key=idempotency_key,
            created_at=now,
            updated_at=now,
        )
        turn.proposed_call_count = next_seq
        turn.updated_at = now
        self.session.add(row)
        self.session.add(turn)
        self.session.commit()
        self.session.refresh(row)
        return _tool_call(row)

    def request_approval(
        self,
        tool_call_id: str,
        *,
        reason: str,
        impact: str,
        required_action: str,
        risk: str,
    ) -> tuple[AgentApproval, str]:
        call = self.session.get(AgentToolCallTable, tool_call_id)
        if call is None:
            raise AgentRecordNotFound(tool_call_id)
        existing = self.session.exec(
            select(AgentApprovalTable).where(
                AgentApprovalTable.tool_call_id == tool_call_id
            )
        ).first()
        if existing is not None:
            raise ApprovalDecisionConflict("approval already exists")
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = _utcnow()
        row = AgentApprovalTable(
            id=uuid.uuid4().hex,
            conversation_id=call.conversation_id,
            turn_id=call.turn_id,
            tool_call_id=call.id,
            status=ApprovalStatus.WAITING_USER.value,
            reason=reason,
            impact=impact,
            required_action=required_action,
            risk=risk,
            resume_token_hash=token_hash,
            created_at=now,
        )
        call.status = ToolCallStatus.WAITING_USER.value
        call.approval_id = row.id
        call.updated_at = now
        turn = self.session.get(AgentTurnTable, call.turn_id)
        conversation = self.session.get(ConversationTable, call.conversation_id)
        assert turn is not None and conversation is not None
        turn.status = TurnStatus.WAITING_USER.value
        turn.updated_at = now
        conversation.status = ConversationStatus.WAITING_USER.value
        conversation.updated_at = now
        self.session.add(row)
        self.session.add(call)
        self.session.add(turn)
        self.session.add(conversation)
        self.session.commit()
        self.session.refresh(row)
        return _approval(row), token

    def decide_approval(
        self,
        approval_id: str,
        *,
        decision: ApprovalDecision,
        idempotency_key: str,
    ) -> AgentApproval:
        row = self.session.get(AgentApprovalTable, approval_id)
        if row is None:
            raise AgentRecordNotFound(approval_id)
        target = (
            ApprovalStatus.APPROVED
            if decision == ApprovalDecision.APPROVE
            else ApprovalStatus.REJECTED
        )
        if row.status != ApprovalStatus.WAITING_USER.value:
            if (
                row.status == target.value
                and row.decision_idempotency_key == idempotency_key
            ):
                return _approval(row)
            raise ApprovalDecisionConflict(approval_id)
        now = _utcnow()
        result = self.session.exec(
            update(AgentApprovalTable)
            .where(AgentApprovalTable.id == approval_id)
            .where(AgentApprovalTable.status == ApprovalStatus.WAITING_USER.value)
            .values(
                status=target.value,
                decision_idempotency_key=idempotency_key,
                resolved_at=now,
            )
        )
        if result.rowcount != 1:
            self.session.rollback()
            raise ApprovalDecisionConflict(approval_id)
        self.session.commit()
        saved = self.session.get(AgentApprovalTable, approval_id)
        assert saved is not None
        return _approval(saved)

    def decide_approval_once(
        self,
        approval_id: str,
        *,
        decision: ApprovalDecision,
        idempotency_key: str,
    ) -> tuple[AgentApproval, bool]:
        """Resolve an approval and report whether this caller won the CAS."""
        row = self.session.get(AgentApprovalTable, approval_id)
        if row is None:
            raise AgentRecordNotFound(approval_id)
        was_waiting = row.status == ApprovalStatus.WAITING_USER.value
        approval = self.decide_approval(
            approval_id,
            decision=decision,
            idempotency_key=idempotency_key,
        )
        return approval, was_waiting

    def get_approval(self, approval_id: str) -> AgentApproval:
        row = self.session.get(AgentApprovalTable, approval_id)
        if row is None:
            raise AgentRecordNotFound(approval_id)
        return _approval(row)

    def get_tool_call(self, tool_call_id: str) -> AgentToolCall:
        row = self.session.get(AgentToolCallTable, tool_call_id)
        if row is None:
            raise AgentRecordNotFound(tool_call_id)
        return _tool_call(row)

    def claim_approved_tool_call(self, approval_id: str) -> AgentToolCall | None:
        approval = self.session.get(AgentApprovalTable, approval_id)
        if approval is None:
            raise AgentRecordNotFound(approval_id)
        if approval.status != ApprovalStatus.APPROVED.value:
            return None
        now = _utcnow()
        turn_still_waiting = exists(
            select(AgentTurnTable.id)
            .where(AgentTurnTable.id == AgentToolCallTable.turn_id)
            .where(AgentTurnTable.status == TurnStatus.WAITING_USER.value)
        )
        result = self.session.exec(
            update(AgentToolCallTable)
            .where(AgentToolCallTable.id == approval.tool_call_id)
            .where(AgentToolCallTable.status == ToolCallStatus.WAITING_USER.value)
            .where(turn_still_waiting)
            .values(status=ToolCallStatus.RUNNING.value, updated_at=now)
        )
        if result.rowcount != 1:
            self.session.rollback()
            return None
        self.session.commit()
        return self.get_tool_call(approval.tool_call_id)

    def block_unsupported_approval_resume(
        self, approval_id: str, *, failure_payload: dict[str, Any]
    ) -> AgentTurn | None:
        """Stop one still-waiting approved or commented resume. The decision stays."""

        approval = self.session.get(AgentApprovalTable, approval_id)
        if approval is None:
            raise AgentRecordNotFound(approval_id)
        if approval.status not in {
            ApprovalStatus.APPROVED.value,
            ApprovalStatus.REJECTED.value,
        }:
            return None
        waiting = self.session.get(AgentToolCallTable, approval.tool_call_id)
        if waiting is None or waiting.turn_id != approval.turn_id:
            return None
        comment = str((waiting.result_summary or {}).get("rejection_comment") or "").strip()
        if approval.status == ApprovalStatus.REJECTED.value and not comment:
            return None
        now = _utcnow()
        code = "PREFERENCE_SNAPSHOT_UNSUPPORTED"
        if approval.status == ApprovalStatus.APPROVED.value:
            call_values = {
                "status": ToolCallStatus.FAILED.value,
                "error_code": code,
                "result_summary": {
                    "error": {
                        "code": code,
                        "message": (
                            "The stored preference snapshot is unsupported; "
                            "the approved tool was not executed"
                        ),
                        "retryable": False,
                    }
                },
                "updated_at": now,
                "completed_at": now,
            }
        else:
            error = AgentToolError(
                code="USER_REJECTED",
                message=f"The user rejected the proposed action and commented: {comment}",
                resolution=(
                    "Do not re-propose the same call. The stored preference snapshot "
                    "is unsupported, so this turn stops before another model step"
                ),
                retryable=False,
                user_message=f"你拒绝了这一步，并说明：「{comment}」",
            )
            call_values = {
                "status": ToolCallStatus.REJECTED.value,
                "error_code": error.code,
                "result_summary": {
                    "error": error.model_dump(mode="json"),
                    "rejection_comment": comment,
                },
                "updated_at": now,
                "completed_at": now,
            }
        turn_waiting = exists(
            select(AgentTurnTable.id)
            .where(AgentTurnTable.id == AgentToolCallTable.turn_id)
            .where(AgentTurnTable.status == TurnStatus.WAITING_USER.value)
        )
        approval_unchanged = exists(
            select(AgentApprovalTable.id)
            .where(AgentApprovalTable.id == approval_id)
            .where(AgentApprovalTable.tool_call_id == AgentToolCallTable.id)
            .where(AgentApprovalTable.turn_id == AgentToolCallTable.turn_id)
            .where(AgentApprovalTable.status == approval.status)
        )
        call_result = self.session.exec(
            update(AgentToolCallTable)
            .where(AgentToolCallTable.id == approval.tool_call_id)
            .where(AgentToolCallTable.status == ToolCallStatus.WAITING_USER.value)
            .where(turn_waiting)
            .where(approval_unchanged)
            .values(**call_values)
        )
        if call_result.rowcount != 1:
            self.session.rollback()
            return None
        turn_result = self.session.exec(
            update(AgentTurnTable)
            .where(AgentTurnTable.id == approval.turn_id)
            .where(AgentTurnTable.status == TurnStatus.WAITING_USER.value)
            .values(
                status=TurnStatus.FAILED.value,
                error_code=code,
                updated_at=now,
                completed_at=now,
            )
        )
        if turn_result.rowcount != 1:
            self.session.rollback()
            return None
        self.session.exec(
            update(ConversationTable)
            .where(ConversationTable.id == approval.conversation_id)
            .where(ConversationTable.active_turn_id == approval.turn_id)
            .values(
                active_turn_id=None,
                status=ConversationStatus.FAILED.value,
                updated_at=now,
            )
        )
        conversation = self.session.get(ConversationTable, approval.conversation_id)
        if conversation is None:
            self.session.rollback()
            return None
        next_seq = conversation.last_event_seq + 1
        self.session.add(
            ConversationEventTable(
                id=uuid.uuid4().hex,
                conversation_id=approval.conversation_id,
                seq=next_seq,
                event_type=ConversationEventType.TURN_FAILED.value,
                payload=failure_payload,
            )
        )
        conversation.last_event_seq = next_seq
        conversation.updated_at = now
        self.session.add(conversation)
        self.session.commit()
        return self.get_turn(approval.turn_id)

    def set_rejection_comment(self, approval_id: str, comment: str) -> None:
        """Keep the user's rejection comment on the waiting call until resume() reads it."""
        approval = self.session.get(AgentApprovalTable, approval_id)
        if approval is None:
            raise AgentRecordNotFound(approval_id)
        row = self.session.get(AgentToolCallTable, approval.tool_call_id)
        if row is None or row.status != ToolCallStatus.WAITING_USER.value:
            return
        row.result_summary = {**(row.result_summary or {}), "rejection_comment": comment[:500]}
        self.session.add(row)
        self.session.commit()

    def reject_approved_tool_call(self, approval_id: str) -> AgentToolCall | None:
        approval = self.session.get(AgentApprovalTable, approval_id)
        if approval is None:
            raise AgentRecordNotFound(approval_id)
        if approval.status != ApprovalStatus.REJECTED.value:
            return None
        now = _utcnow()
        waiting = self.session.get(AgentToolCallTable, approval.tool_call_id)
        comment = ((waiting.result_summary or {}).get("rejection_comment") if waiting else None) or ""
        comment = str(comment).strip()
        if comment:
            error = AgentToolError(
                code="USER_REJECTED",
                message=f"The user rejected the proposed action and commented: {comment}",
                resolution=(
                    "Do not re-propose the same call. Adapt the next step to the user's comment "
                    "(for example a narrower change), or ask one short clarifying question"
                ),
                retryable=False,
                user_message=f"你拒绝了这一步，并说明：「{comment}」",
            )
        else:
            error = AgentToolError(
                code="USER_REJECTED",
                message="The user rejected the proposed action without a comment. The turn ends here",
                resolution="Do nothing further in this turn",
                retryable=False,
                user_message="你拒绝了这一步，没有做任何改动。",
            )
        result = self.session.exec(
            update(AgentToolCallTable)
            .where(AgentToolCallTable.id == approval.tool_call_id)
            .where(AgentToolCallTable.status == ToolCallStatus.WAITING_USER.value)
            .values(
                status=ToolCallStatus.REJECTED.value,
                error_code=error.code,
                result_summary={"error": error.model_dump(mode="json")},
                updated_at=now,
                completed_at=now,
            )
        )
        if result.rowcount != 1:
            self.session.rollback()
            return None
        self.session.commit()
        return self.get_tool_call(approval.tool_call_id)

    def resume_turn(self, turn_id: str) -> AgentTurn:
        row = self.session.get(AgentTurnTable, turn_id)
        if row is None:
            raise AgentRecordNotFound(turn_id)
        if row.status == TurnStatus.WAITING_USER.value:
            now = _utcnow()
            row.status = TurnStatus.RUNNING.value
            row.updated_at = now
            self.session.exec(
                update(ConversationTable)
                .where(ConversationTable.id == row.conversation_id)
                .where(ConversationTable.active_turn_id == turn_id)
                .values(status=ConversationStatus.RESPONDING.value, updated_at=now)
            )
            self.session.add(row)
            self.session.commit()
            self.session.refresh(row)
        return _turn(row)

    def get_turn(self, turn_id: str) -> AgentTurn:
        row = self.session.get(AgentTurnTable, turn_id)
        if row is None:
            raise AgentRecordNotFound(turn_id)
        return _turn(row)

    def previous_turn(self, conversation_id: str, before_turn_id: str) -> AgentTurn | None:
        """The turn created just before ``before_turn_id`` in this conversation."""
        current = self.session.get(AgentTurnTable, before_turn_id)
        if current is None:
            return None
        row = self.session.exec(
            select(AgentTurnTable)
            .where(AgentTurnTable.conversation_id == conversation_id)
            .where(AgentTurnTable.id != before_turn_id)
            .where(AgentTurnTable.created_at <= current.created_at)
            .order_by(AgentTurnTable.created_at.desc())
        ).first()
        return _turn(row) if row is not None else None

    def get_latest_failed_turn(self, conversation_id: str) -> AgentTurn | None:
        row = self.session.exec(
            select(AgentTurnTable)
            .where(AgentTurnTable.conversation_id == conversation_id)
            .where(AgentTurnTable.status == TurnStatus.FAILED.value)
            .order_by(AgentTurnTable.updated_at.desc())
        ).first()
        return _turn(row) if row is not None else None

    def mark_turn_running(self, turn_id: str) -> AgentTurn:
        row = self.session.get(AgentTurnTable, turn_id)
        if row is None:
            raise AgentRecordNotFound(turn_id)
        if row.status == TurnStatus.ACCEPTED.value:
            row.status = TurnStatus.RUNNING.value
            row.updated_at = _utcnow()
            self.session.add(row)
            self.session.commit()
            self.session.refresh(row)
        return _turn(row)

    def set_turn_skill(
        self, turn_id: str, *, skill_id: str, skill_version: str
    ) -> AgentTurn:
        row = self.session.get(AgentTurnTable, turn_id)
        if row is None:
            raise AgentRecordNotFound(turn_id)
        row.skill_id = skill_id
        row.skill_version = skill_version
        row.updated_at = _utcnow()
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _turn(row)

    def update_turn_continuation(self, turn_id: str, patch: dict) -> AgentTurn:
        """Merge ``patch`` into the turn's continuation (frozen model context, anchored notes)."""
        row = self.session.get(AgentTurnTable, turn_id)
        if row is None:
            raise AgentRecordNotFound(turn_id)
        row.continuation = {**dict(row.continuation or {}), **patch}
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _turn(row)

    def turns_by_ids(self, turn_ids: list[str]) -> dict[str, AgentTurn]:
        if not turn_ids:
            return {}
        rows = self.session.exec(
            select(AgentTurnTable).where(AgentTurnTable.id.in_(turn_ids))
        ).all()
        return {row.id: _turn(row) for row in rows}

    def list_conversation_turns(self, conversation_id: str) -> list[AgentTurn]:
        rows = self.session.exec(
            select(AgentTurnTable)
            .where(AgentTurnTable.conversation_id == conversation_id)
            .order_by(AgentTurnTable.created_at.asc())
        ).all()
        return [_turn(row) for row in rows]

    def begin_model_operation(self, turn_id: str, *, kind: str) -> AgentTurn:
        row = self.session.get(AgentTurnTable, turn_id)
        if row is None:
            raise AgentRecordNotFound(turn_id)
        now = _utcnow()
        row.model_operation_status = "running"
        row.continuation = {
            **dict(row.continuation or {}),
            "model_operation_id": uuid.uuid4().hex,
            "model_operation_kind": kind,
            "model_operation_started_at": now.isoformat(),
        }
        row.updated_at = now
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _turn(row)

    def finish_model_operation(
        self, turn_id: str, *, status: str
    ) -> AgentTurn:
        row = self.session.get(AgentTurnTable, turn_id)
        if row is None:
            raise AgentRecordNotFound(turn_id)
        now = _utcnow()
        row.model_operation_status = status
        row.continuation = {
            **dict(row.continuation or {}),
            "model_operation_finished_at": now.isoformat(),
        }
        row.updated_at = now
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _turn(row)

    def page_messages(
        self,
        conversation_id: str,
        *,
        limit: int,
        cursor: str | None = None,
    ) -> tuple[list[ConversationMessage], str | None]:
        offset = int(cursor) if cursor else 0
        rows = self.session.exec(
            select(ConversationMessageTable)
            .where(ConversationMessageTable.conversation_id == conversation_id)
            .order_by(ConversationMessageTable.seq.asc())
            .offset(offset)
            .limit(limit + 1)
        ).all()
        has_more = len(rows) > limit
        items = rows[:limit]
        return (
            [_message(row) for row in items],
            str(offset + limit) if has_more else None,
        )

    def get_message(self, message_id: str) -> ConversationMessage | None:
        row = self.session.get(ConversationMessageTable, message_id)
        return _message(row) if row is not None else None

    def append_message(
        self,
        conversation_id: str,
        *,
        role: MessageRole,
        content: str,
        turn_id: str | None = None,
        tool_call_id: str | None = None,
        task_id: str | None = None,
        evidence_ids: list[str] | None = None,
        meta: dict | None = None,
    ) -> ConversationMessage:
        conversation = self.session.get(ConversationTable, conversation_id)
        if conversation is None:
            raise AgentRecordNotFound(conversation_id)
        next_seq = conversation.last_message_seq + 1
        row = ConversationMessageTable(
            id=uuid.uuid4().hex,
            conversation_id=conversation_id,
            seq=next_seq,
            role=role.value,
            content=content,
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            task_id=task_id,
            evidence_ids=evidence_ids or [],
            meta=meta or {},
        )
        conversation.last_message_seq = next_seq
        conversation.updated_at = _utcnow()
        self.session.add(row)
        self.session.add(conversation)
        self.session.commit()
        self.session.refresh(row)
        return _message(row)

    def complete_tool_call(
        self,
        tool_call_id: str,
        *,
        result: Any | None = None,
        error: AgentToolError | None = None,
    ) -> AgentToolCall:
        row = self.session.get(AgentToolCallTable, tool_call_id)
        if row is None:
            raise AgentRecordNotFound(tool_call_id)
        now = _utcnow()
        result_error = (
            result.error
            if result is not None and getattr(result, "ok", True) is False
            else None
        )
        if error is not None or result_error is not None:
            failure = error or result_error
            assert failure is not None
            row.status = ToolCallStatus.FAILED.value
            row.error_code = failure.code
            row.result_summary = (
                result.model_dump(mode="json", warnings=False)
                if result is not None
                else {"error": failure.model_dump(mode="json")}
            )
        else:
            row.status = ToolCallStatus.COMPLETED.value
            row.result_summary = (
                result.model_dump(mode="json", warnings=False) if result else {}
            )
            if result is not None:
                row.task_id = result.task_id
                row.evidence_ids = list(result.evidence_ids)
        row.updated_at = now
        row.completed_at = now
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _tool_call(row)

    def list_tool_calls_for_turn(self, turn_id: str) -> list[AgentToolCall]:
        rows = self.session.exec(
            select(AgentToolCallTable)
            .where(AgentToolCallTable.turn_id == turn_id)
            .order_by(AgentToolCallTable.call_seq)
        ).all()
        return [_tool_call(row) for row in rows]

    def latest_completed_tool_call(
        self, conversation_id: str, tool_name: str
    ) -> AgentToolCall | None:
        row = self.session.exec(
            select(AgentToolCallTable)
            .where(AgentToolCallTable.conversation_id == conversation_id)
            .where(AgentToolCallTable.tool_name == tool_name)
            .where(AgentToolCallTable.status == ToolCallStatus.COMPLETED.value)
            .order_by(AgentToolCallTable.updated_at.desc())
        ).first()
        return _tool_call(row) if row is not None else None

    def rename_conversation(self, conversation_id: str, title: str) -> Conversation:
        row = self.session.get(ConversationTable, conversation_id)
        if row is None:
            raise AgentRecordNotFound(conversation_id)
        row.title = title
        row.updated_at = _utcnow()
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _conversation(row)

    def touch_conversation(self, conversation_id: str) -> None:
        row = self.session.get(ConversationTable, conversation_id)
        if row is None:
            raise AgentRecordNotFound(conversation_id)
        row.updated_at = _utcnow()
        self.session.add(row)
        self.session.commit()

    def list_pending_approvals(self, conversation_id: str) -> list[AgentApproval]:
        rows = self.session.exec(
            select(AgentApprovalTable)
            .where(AgentApprovalTable.conversation_id == conversation_id)
            .where(AgentApprovalTable.status == ApprovalStatus.WAITING_USER.value)
            .order_by(AgentApprovalTable.created_at.asc())
        ).all()
        return [_approval(row) for row in rows]

    def list_resolved_approvals_pending_resume(self) -> list[AgentApproval]:
        rows = self.session.exec(
            select(AgentApprovalTable)
            .join(
                AgentToolCallTable,
                AgentToolCallTable.id == AgentApprovalTable.tool_call_id,
            )
            .join(AgentTurnTable, AgentTurnTable.id == AgentApprovalTable.turn_id)
            .where(
                AgentApprovalTable.status.in_(
                    [ApprovalStatus.APPROVED.value, ApprovalStatus.REJECTED.value]
                )
            )
            .where(AgentToolCallTable.status == ToolCallStatus.WAITING_USER.value)
            .where(AgentTurnTable.status == TurnStatus.WAITING_USER.value)
            .order_by(AgentApprovalTable.resolved_at.asc())
        ).all()
        return [_approval(row) for row in rows]

    def list_ambiguous_approved_tool_turns(self) -> list[AgentTurn]:
        rows = self.session.exec(
            select(AgentTurnTable)
            .join(AgentToolCallTable, AgentToolCallTable.turn_id == AgentTurnTable.id)
            .join(
                AgentApprovalTable,
                AgentApprovalTable.id == AgentToolCallTable.approval_id,
            )
            .where(AgentTurnTable.status == TurnStatus.WAITING_USER.value)
            .where(AgentToolCallTable.status == ToolCallStatus.RUNNING.value)
            .where(AgentApprovalTable.status == ApprovalStatus.APPROVED.value)
        ).all()
        return [_turn(row) for row in rows]

    def fail_turn(self, turn_id: str, *, error_code: str) -> AgentTurn:
        row = self.session.get(AgentTurnTable, turn_id)
        if row is None:
            raise AgentRecordNotFound(turn_id)
        row.error_code = error_code
        self.session.add(row)
        self.session.commit()
        return self.finish_turn(turn_id, status=TurnStatus.FAILED)

    def list_turns_by_statuses(self, statuses: set[TurnStatus]) -> list[AgentTurn]:
        if not statuses:
            return []
        rows = self.session.exec(
            select(AgentTurnTable)
            .where(AgentTurnTable.status.in_([status.value for status in statuses]))
            .order_by(AgentTurnTable.created_at.asc())
        ).all()
        return [_turn(row) for row in rows]
