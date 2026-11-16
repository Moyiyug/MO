"""API-facing durable Conversation service (PRD F-016/F-017)."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from functools import lru_cache
from typing import Any, Protocol

from sqlalchemy.engine import Engine
from sqlmodel import Session

from ..agents.tools.registry import sanitize_summary
from ..models.notebook import NotebookSettings
from ..models.agent import (
    AgentApprovalPresentation,
    AgentToolCallPresentation,
    Conversation,
    ConversationCreateRequest,
    ConversationMessage,
    ConversationPage,
    MessageAcceptedResponse,
    MessageCreateRequest,
    MessagePage,
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    TurnStatus,
)
from ..storage.agent_repository import AgentRepository
from .agent_failure_presentation import failure_presentation


_TOOL_STATUS_SUMMARIES = {
    "completed": "This controlled research action completed.",
    "failed": "This controlled research action could not be completed.",
    "rejected": "This controlled research action was rejected.",
    "waiting_user": "This controlled research action is waiting for confirmation.",
    "running": "This controlled research action is in progress.",
    "proposed": "This controlled research action is ready to start.",
}


def _recorded_snapshot(continuation: dict | None):
    from .notebook_lens import recorded_lens_snapshot

    return recorded_lens_snapshot((continuation or {}).get("preference_snapshot"))


def _safe_projection_text(value: Any, *, fallback: str | None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return fallback
    sanitized = sanitize_summary(value.strip(), max_chars=240)
    if not isinstance(sanitized, str) or "[redacted]" in sanitized.lower():
        return fallback
    return sanitized


def _tool_result_presentation(call) -> tuple[str, str | None]:
    """Project only explicitly allowed result fields into a safe read model."""

    result = call.result_summary if isinstance(call.result_summary, dict) else {}
    data = result.get("data")
    error = result.get("error")
    summary_candidate = data.get("summary") if isinstance(data, dict) else None
    next_action_candidate = result.get("next_action")

    if call.status.value in {"failed", "rejected"} and isinstance(error, dict):
        summary_candidate = error.get("user_message") or error.get("message")
        next_action_candidate = error.get("user_next") or error.get("resolution")

    fallback = _TOOL_STATUS_SUMMARIES[call.status.value]
    summary = _safe_projection_text(summary_candidate, fallback=fallback)
    next_action = _safe_projection_text(next_action_candidate, fallback=None)
    assert summary is not None
    return summary, next_action


def _tool_repro_run(call) -> str | None:
    if not call.tool_name.startswith('repro.') or call.status.value != 'completed':
        return None
    result = call.result_summary if isinstance(call.result_summary, dict) else {}
    data = result.get('data')
    run_id = data.get('run_id') if isinstance(data, dict) else None
    return run_id if isinstance(run_id, str) and re.fullmatch(r'[0-9a-f]{12}', run_id) else None


def _model_moved_on(call, repository) -> bool:
    """After this lookup the model went on to answer from notebook sources or ran an approved
    action, and never hit the pick-required gate: the candidates were context, not a question."""
    lister = getattr(repository, "list_tool_calls_for_turn", None)
    if repository is None or lister is None:
        return False
    try:
        later = [item for item in lister(call.turn_id) if item.call_seq > call.call_seq]
    except Exception:
        return False
    if any(item.error_code == "TASK_CHOICE_REQUIRED" for item in later):
        return False
    return any(
        item.tool_name.startswith("source_read.")
        or (item.approval_id is not None and item.status.value == "completed")
        for item in later
    )


def _tool_choices(call, repository=None) -> list[dict[str, Any]]:
    """Expose find_tasks candidates as pickable cards (title/status/time only shown)."""
    if call.tool_name != "task_manage.find_tasks" or call.status.value != "completed":
        return []
    if _model_moved_on(call, repository):
        return []
    result = call.result_summary if isinstance(call.result_summary, dict) else {}
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    # Only real matches become a pick card; the recent-task fallback is context for the model.
    items = data.get("candidates") or []
    choices = []
    for item in items[:8]:
        if not isinstance(item, dict) or not item.get("task_id"):
            continue
        choices.append(
            {
                "kind": "task",
                "task_id": str(item["task_id"]),
                "title": _safe_projection_text(item.get("title"), fallback="研究任务") or "研究任务",
                "status": str(item.get("status") or ""),
                "updated_at": item.get("updated_at"),
                "has_report": bool(item.get("has_report")),
                "detail": _safe_projection_text(item.get("detail"), fallback=None),
            }
        )
    return choices


class TurnRuntime(Protocol):
    async def run(self, turn_id: str) -> Any: ...
    async def resume(self, approval_id: str) -> Any: ...


class AgentConversationError(RuntimeError):
    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        resolution: str,
        retryable: bool,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.resolution = resolution
        self.retryable = retryable


class ConversationService:
    def __init__(
        self,
        *,
        engine: Engine,
        runtime_factory: Callable[[AgentRepository], TurnRuntime],
    ) -> None:
        self.engine = engine
        self.runtime_factory = runtime_factory
        self._background_tasks: dict[str, asyncio.Task[None]] = {}

    def create(self, payload: ConversationCreateRequest) -> Conversation:
        with Session(self.engine) as session:
            from .learning_preferences import LearningPreferencesService

            prefs = LearningPreferencesService(session).read()
            return AgentRepository(session).create_conversation(
                title=payload.title,
                initial_settings=NotebookSettings(
                    lens=prefs.lens,
                    level=prefs.level,
                    response_length=prefs.response_length,
                    chat_mode=prefs.chat_mode,
                ),
            )

    def get(self, conversation_id: str) -> Conversation:
        with Session(self.engine) as session:
            repository = AgentRepository(session)
            conversation = repository.get_conversation(conversation_id)
            approvals = repository.list_pending_approvals(conversation_id)
            from .agent_approval_details import approval_details

            presented = []
            for approval in approvals:
                try:
                    pending_call = repository.get_tool_call(approval.tool_call_id)
                    action_title, details = approval_details(
                        pending_call.tool_name, pending_call.arguments, session
                    )
                except Exception:
                    action_title, details = None, []
                presented.append(
                    AgentApprovalPresentation(
                        action_title=action_title,
                        details=[detail.model_dump() for detail in details],
                        id=approval.id,
                        tool_call_id=approval.tool_call_id,
                        status=approval.status,
                        reason=approval.reason,
                        impact=approval.impact,
                        required_action=approval.required_action,
                        risk=approval.risk,
                    )
                )
            # pending_approval stays the newest one for older clients; the modal queue reads all.
            pending_approval = presented[-1] if presented else None
            failed_turn = repository.get_latest_failed_turn(conversation_id)
            failure = (
                failure_presentation(failed_turn.id, failed_turn.error_code)
                if failed_turn is not None and failed_turn.error_code
                else None
            )
            active_snapshot = None
            if conversation.active_turn_id:
                active_turn = repository.get_turn(conversation.active_turn_id)
                active_snapshot = _recorded_snapshot(active_turn.continuation)
            return conversation.model_copy(
                update={
                    "pending_approval": pending_approval,
                    "pending_approvals": presented,
                    "failure": failure,
                    "active_turn_preference_snapshot": active_snapshot,
                }
            )

    def list(
        self, *, limit: int, cursor: str | None = None
    ) -> ConversationPage:
        with Session(self.engine) as session:
            items, next_cursor = AgentRepository(session).page_conversations(
                limit=limit, cursor=cursor
            )
        return ConversationPage(items=items, next_cursor=next_cursor)

    def archive(self, conversation_id: str) -> None:
        with Session(self.engine) as session:
            AgentRepository(session).archive_conversation(conversation_id)

    def page_messages(
        self,
        conversation_id: str,
        *,
        limit: int,
        cursor: str | None = None,
    ) -> MessagePage:
        with Session(self.engine) as session:
            repository = AgentRepository(session)
            items, next_cursor = repository.page_messages(
                conversation_id, limit=limit, cursor=cursor
            )
            snapshots = {
                turn_id: _recorded_snapshot(turn.continuation)
                for turn_id, turn in repository.turns_by_ids(
                    [message.turn_id for message in items if message.turn_id]
                ).items()
            }
            projected: list[ConversationMessage] = []
            for message in items:
                message = message.model_copy(
                    update={"preference_snapshot": snapshots.get(message.turn_id) if message.turn_id else None}
                )
                if not message.tool_call_id:
                    projected.append(message)
                    continue
                call = repository.get_tool_call(message.tool_call_id)
                summary, next_action = _tool_result_presentation(call)
                projected.append(
                    message.model_copy(
                        update={
                            "content": "",
                            "tool_presentation": AgentToolCallPresentation(
                                tool_call_id=call.id,
                                skill_id=call.skill_id,
                                skill_version=call.skill_version,
                                tool_name=call.tool_name,
                                tool_version=call.tool_version,
                                status=call.status,
                                task_id=call.task_id,
                                evidence_ids=list(call.evidence_ids),
                                latency_ms=call.latency_ms,
                                error_code=call.error_code,
                                summary=summary,
                                next_action=next_action,
                                choices=_tool_choices(call, repository),
                                repro_run_id=_tool_repro_run(call),
                            ),
                        }
                    )
                )
        return MessagePage(items=projected, next_cursor=next_cursor)

    async def submit_message(
        self,
        conversation_id: str,
        payload: MessageCreateRequest,
    ) -> MessageAcceptedResponse:
        if payload.preferred_skill_id:
            from ..agents.skills.catalog import build_skill_catalog

            try:
                build_skill_catalog().get(payload.preferred_skill_id, "1")
            except LookupError as exc:
                raise AgentConversationError(
                    status_code=400,
                    code="UNKNOWN_SKILL",
                    message="Preferred skill is not in the catalog",
                    resolution="Select a near-term skill: evidence-qa, report-critic, literature-scout, or task-workflow",
                    retryable=False,
                ) from exc
        with Session(self.engine) as session:
            accepted = AgentRepository(session).accept_user_message(
                conversation_id,
                content=payload.content,
                idempotency_key=payload.idempotency_key,
                preferred_skill_id=payload.preferred_skill_id,
                bound_task_id=payload.bound_task_id,
            )
        if not accepted.reused:
            try:
                from .experiment_expression import research_discussion_read_only
                from ..memory.research import record_research_preference

                if not research_discussion_read_only(payload.content):
                    record_research_preference(conversation_id, accepted.message.id)
            except Exception:
                pass
            try:
                with Session(self.engine) as session:
                    from .notebook_service import NotebookService

                    NotebookService(session).maybe_autotitle(conversation_id, payload.content)
            except Exception:
                pass
            self._schedule(accepted.turn.id)
        snapshot = _recorded_snapshot(accepted.turn.continuation)
        if not accepted.reused:
            from ..models.agent import ConversationEventType
            from .conversation_event_bus import ConversationEventBus

            await ConversationEventBus(self.engine).publish(
                conversation_id,
                ConversationEventType.MESSAGE_ACCEPTED,
                {
                    "message_id": accepted.message.id,
                    "turn_id": accepted.turn.id,
                    "preference_snapshot": snapshot.model_dump(mode="json") if snapshot else None,
                },
            )
        return MessageAcceptedResponse(
            conversation_id=conversation_id,
            message_id=accepted.message.id,
            turn_id=accepted.turn.id,
            status=accepted.turn.status,
            preference_snapshot=snapshot,
        )

    async def decide_approval(
        self,
        conversation_id: str,
        approval_id: str,
        payload: ApprovalDecisionRequest,
    ) -> ApprovalDecisionResponse:
        with Session(self.engine) as session:
            repository = AgentRepository(session)
            approval = repository.get_approval(approval_id)
            if approval.conversation_id != conversation_id:
                from ..storage.agent_repository import AgentRecordNotFound

                raise AgentRecordNotFound(approval_id)
            approval, changed = repository.decide_approval_once(
                approval_id,
                decision=payload.decision,
                idempotency_key=payload.idempotency_key,
            )
            comment = (payload.comment or "").strip()
            if changed and comment and approval.status.value == "rejected":
                repository.set_rejection_comment(approval_id, comment)
        if changed:
            self._schedule_resume(approval.turn_id, approval.id)
        return ApprovalDecisionResponse(
            conversation_id=conversation_id,
            approval_id=approval.id,
            turn_id=approval.turn_id,
            status=approval.status,
        )

    def _schedule(self, turn_id: str) -> bool:
        existing = self._background_tasks.get(turn_id)
        if existing is not None and not existing.done():
            return False
        task = asyncio.create_task(self._run(turn_id))
        self._background_tasks[turn_id] = task
        task.add_done_callback(
            lambda completed, key=turn_id: self._background_tasks.pop(key, None)
        )
        return True

    def _schedule_resume(self, turn_id: str, approval_id: str) -> bool:
        existing = self._background_tasks.get(turn_id)
        if existing is not None and not existing.done():
            existing.add_done_callback(
                lambda _completed: self._schedule_resume(turn_id, approval_id)
            )
            return True
        task = asyncio.create_task(self._resume(turn_id, approval_id))
        self._background_tasks[turn_id] = task
        task.add_done_callback(
            lambda completed, key=turn_id: self._background_tasks.pop(key, None)
        )
        return True

    async def _run(self, turn_id: str) -> None:
        try:
            with Session(self.engine) as session:
                repository = AgentRepository(session)
                runtime = self.runtime_factory(repository)
                await runtime.run(turn_id)
        except Exception:
            logging.getLogger(__name__).exception("agent turn %s crashed outside the runtime", turn_id)
            await self._fail_crashed_turn(turn_id)

    async def compact(self, conversation_id: str) -> dict[str, Any]:
        with Session(self.engine) as session:
            repository = AgentRepository(session)
            if getattr(repository.get_conversation(conversation_id), "active_turn_id", None):
                return {"ok": False, "reason": "turn_running"}
            runtime = self.runtime_factory(repository)
            compact_now = getattr(runtime, "compact_now", None)
            if not callable(compact_now):
                return {"ok": False, "reason": "disabled"}
            return await compact_now(conversation_id)

    async def _resume(self, turn_id: str, approval_id: str) -> None:
        try:
            with Session(self.engine) as session:
                repository = AgentRepository(session)
                runtime = self.runtime_factory(repository)
                await runtime.resume(approval_id)
        except Exception:
            logging.getLogger(__name__).exception("agent resume %s crashed", turn_id)
            # A resume runs while the turn still reads waiting_user (seen: a regeneration
            # crashed after approval and the card's call stayed "running").
            await self._fail_crashed_turn(turn_id, resumed=True)

    async def _fail_crashed_turn(
        self, turn_id: str, *, attempts: int = 5, resumed: bool = False
    ) -> None:
        """Mark a crashed turn failed so the UI never spins forever.

        Seen in a real run: SQLite "database is locked" hit both the turn and the
        runtime's own failure write, leaving the turn "running" until restart. Retry the
        failure write in a fresh session with backoff.
        """
        for attempt in range(attempts):
            try:
                with Session(self.engine) as session:
                    repository = AgentRepository(session)
                    turn = repository.get_turn(turn_id)
                    active = {TurnStatus.RUNNING, TurnStatus.ACCEPTED}
                    if resumed:
                        active.add(TurnStatus.WAITING_USER)
                    if turn.status not in active:
                        return
                    runtime = self.runtime_factory(repository)
                    fail = getattr(runtime, "_fail", None)
                    if callable(fail):
                        fail(turn_id, "AGENT_INTERNAL_ERROR")
                    else:
                        repository.fail_turn(turn_id, error_code="AGENT_INTERNAL_ERROR")
                    return
            except Exception:
                logging.getLogger(__name__).warning(
                    "could not mark crashed turn %s failed (attempt %d)", turn_id, attempt + 1
                )
                await asyncio.sleep(min(2 ** attempt, 10))

    async def reconcile_startup(self) -> list[str]:
        with Session(self.engine) as session:
            repository = AgentRepository(session)
            running = repository.list_turns_by_statuses({TurnStatus.RUNNING})
            accepted = repository.list_turns_by_statuses({TurnStatus.ACCEPTED})
            resolved_approvals = (
                repository.list_resolved_approvals_pending_resume()
            )
            ambiguous_tools = repository.list_ambiguous_approved_tool_turns()
            for turn in running:
                repository.fail_turn(
                    turn.id, error_code="AMBIGUOUS_RECOVERY"
                )
            for turn in ambiguous_tools:
                repository.fail_turn(
                    turn.id, error_code="AMBIGUOUS_TOOL_EFFECT"
                )
        recovered: list[str] = []
        for turn in accepted:
            if self._schedule(turn.id):
                recovered.append(turn.id)
        for approval in resolved_approvals:
            if self._schedule_resume(approval.turn_id, approval.id):
                recovered.append(approval.turn_id)
        return recovered


def _build_runtime(repository: AgentRepository):
    from ..adapters.model_gateway.gateway import get_model_gateway
    from ..agents.model_protocol import GatewayAgentModelClient
    from ..agents.runtime import AgentTurnRuntime
    from ..agents.skills.catalog import build_skill_catalog
    from ..agents.tools.domain_tools import build_agent_tool_registry
    from ..models.agent import AgentToolError
    from ..agents.policy import EvidenceDescriptor
    from ..storage.repositories import EvidenceRepository
    from .agent_research_facade import AgentDomainServiceFacade
    from .execution_service import get_execution_service

    facade = AgentDomainServiceFacade(
        session=repository.session,
        execution_service=get_execution_service(),
    )

    def evidence_loader(task_id: str) -> dict[str, EvidenceDescriptor]:
        if not task_id:
            return {}
        return {
            item.id: EvidenceDescriptor(
                id=item.id,
                task_id=item.task_id,
                source_type=item.source_type.value,
            )
            for item in EvidenceRepository(repository.session).list_by_task(task_id)
        }

    from .notebook_service import NotebookService

    return AgentTurnRuntime(
        notebook=NotebookService(repository.session),
        repository=repository,
        skills=build_skill_catalog(),
        registry=build_agent_tool_registry(facade),
        model=GatewayAgentModelClient(get_model_gateway()),
        evidence_loader=evidence_loader,
    )


@lru_cache
def get_conversation_service() -> ConversationService:
    from ..storage.db import get_engine

    return ConversationService(
        engine=get_engine(),
        runtime_factory=_build_runtime,
    )


def reset_conversation_service_cache() -> None:
    get_conversation_service.cache_clear()
