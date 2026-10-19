"""Bounded autonomous Agent turn runtime (PRD F-016/F-017)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from ..adapters.model_gateway.gateway import ModelCallError
from ..adapters.model_gateway.profiles import ModelConfigError
from ..models.agent import (
    AgentToolError,
    ConversationEventType,
    MessageRole,
    TurnStatus,
)
from .model_protocol import AgentModelClient, AgentModelTurn
from .policy import (
    AgentPolicyGuard,
    EvidenceDescriptor,
    PolicyContext,
    validate_assistant_claims,
)
from .skills.catalog import SkillCatalog
from .tools.contracts import AgentToolContext
from .tools.registry import AgentToolRegistry, sanitize_summary


class TurnOutcome(BaseModel):
    turn_id: str
    status: TurnStatus
    proposed_call_count: int
    error_code: str | None = None
    requires_approval: bool = False
    approval_id: str | None = None
    assistant_message_id: str | None = None


class AgentTurnRuntime:
    def __init__(
        self,
        *,
        repository: Any,
        skills: SkillCatalog,
        registry: AgentToolRegistry,
        model: AgentModelClient,
        evidence_loader: Callable[[str], dict[str, EvidenceDescriptor]],
    ) -> None:
        self.repository = repository
        self.skills = skills
        self.registry = registry
        self.model = model
        self.evidence_loader = evidence_loader
        self.policy = AgentPolicyGuard()

    async def run(self, turn_id: str) -> TurnOutcome:
        turn = self.repository.mark_turn_running(turn_id)
        messages = self._model_messages(turn)
        try:
            if turn.skill_id is None or turn.skill_version is None:
                self.repository.begin_model_operation(
                    turn_id, kind="select_skill"
                )
                try:
                    skill_id, skill_version = await self.model.select_skill(
                        messages, self.skills.all()
                    )
                except Exception:
                    self.repository.finish_model_operation(
                        turn_id, status="ambiguous"
                    )
                    raise
                self.repository.finish_model_operation(
                    turn_id, status="completed"
                )
                self.skills.get(skill_id, skill_version)
                turn = self.repository.set_turn_skill(
                    turn_id, skill_id=skill_id, skill_version=skill_version
                )
            skill = self.skills.get(turn.skill_id, turn.skill_version)

            while True:
                turn = self.repository.get_turn(turn_id)
                if turn.proposed_call_count >= 6:
                    return self._fail(turn_id, "TOOL_CALL_LIMIT_REACHED")
                allowed_definitions = [
                    tool
                    for tool in self.registry.all()
                    if tool.qualified_name in skill.allowed_tools
                ]
                self.repository.begin_model_operation(turn_id, kind="complete")
                try:
                    reply = await self.model.complete(
                        self._model_messages(turn),
                        allowed_definitions,
                        need_reasoning=skill.id in {
                            "research-design",
                            "report-critic",
                        },
                        long_context=skill.id in {
                            "evidence-qa",
                            "research-design",
                            "report-critic",
                        },
                    )
                except Exception:
                    self.repository.finish_model_operation(
                        turn_id, status="ambiguous"
                    )
                    raise
                self.repository.finish_model_operation(
                    turn_id, status="completed"
                )
                normalized = (
                    reply
                    if isinstance(reply, AgentModelTurn)
                    else AgentModelTurn(
                        content=reply.content, tool_calls=reply.tool_calls
                    )
                )
                if not normalized.tool_calls:
                    return self._complete_final(turn_id, normalized)
                for proposed in normalized.tool_calls:
                    turn = self.repository.get_turn(turn_id)
                    call = self.repository.record_tool_call(
                        turn_id=turn_id,
                        skill_id=skill.id,
                        skill_version=skill.version,
                        tool_name=proposed.name,
                        tool_version="1",
                        arguments=proposed.arguments,
                        idempotency_key=proposed.id or uuid.uuid4().hex,
                    )
                    turn = self.repository.get_turn(turn_id)
                    if turn.proposed_call_count >= 6:
                        return self._fail(turn_id, "TOOL_CALL_LIMIT_REACHED")
                    try:
                        definition = self.registry.get(proposed.name, "1")
                    except LookupError:
                        error = AgentToolError(
                            code="TOOL_NOT_FOUND",
                            message="The model proposed an unregistered tool",
                            resolution="Select a registered tool",
                            retryable=True,
                        )
                        self.repository.complete_tool_call(call.id, error=error)
                        self.repository.append_message(
                            turn.conversation_id,
                            role=MessageRole.TOOL,
                            content=json.dumps(error.model_dump(mode="json")),
                            turn_id=turn_id,
                            tool_call_id=call.id,
                        )
                        continue
                    try:
                        parsed_args = definition.args_model.model_validate(
                            proposed.arguments
                        )
                    except Exception:
                        error = AgentToolError(
                            code="INVALID_TOOL_ARGUMENTS",
                            message="Tool arguments did not match the registered schema",
                            resolution="Correct the arguments using the published JSON schema",
                            retryable=True,
                        )
                        self.repository.complete_tool_call(call.id, error=error)
                        self.repository.append_message(
                            turn.conversation_id,
                            role=MessageRole.TOOL,
                            content=json.dumps(error.model_dump(mode="json")),
                            turn_id=turn_id,
                            tool_call_id=call.id,
                        )
                        continue
                    decision = self.policy.evaluate(
                        skill,
                        definition,
                        parsed_args,
                        PolicyContext(
                            proposed_call_count=turn.proposed_call_count,
                            task_id=proposed.arguments.get("task_id"),
                        ),
                    )
                    if decision.requires_approval:
                        approval, _token = self.repository.request_approval(
                            call.id,
                            reason="The proposed Agent action requires user approval",
                            impact=definition.description,
                            required_action="Approve or reject this tool call",
                            risk=definition.risk,
                        )
                        self.repository.append_event(
                            turn.conversation_id,
                            ConversationEventType.WAITING_USER,
                            {
                                "approval_id": approval.id,
                                "reason": approval.reason,
                                "impact": approval.impact,
                                "required_action": approval.required_action,
                            },
                        )
                        return TurnOutcome(
                            turn_id=turn_id,
                            status=TurnStatus.WAITING_USER,
                            proposed_call_count=turn.proposed_call_count,
                            requires_approval=True,
                            approval_id=approval.id,
                        )
                    if decision.error is not None:
                        self.repository.complete_tool_call(
                            call.id, error=decision.error
                        )
                        continue
                    result = await self.registry.invoke(
                        skill_id=skill.id,
                        skill_version=skill.version,
                        allowed_tools=skill.allowed_tools,
                        tool_name=proposed.name,
                        tool_version="1",
                        context=AgentToolContext(
                            conversation_id=turn.conversation_id,
                            turn_id=turn_id,
                            call_id=call.id,
                        ),
                        arguments=proposed.arguments,
                    )
                    self.repository.complete_tool_call(call.id, result=result)
                    self.repository.append_message(
                        turn.conversation_id,
                        role=MessageRole.TOOL,
                        content=json.dumps(
                            sanitize_summary(
                                result.model_dump(mode="json", warnings=False)
                            ),
                            ensure_ascii=False,
                        ),
                        turn_id=turn_id,
                        tool_call_id=call.id,
                        task_id=result.task_id,
                        evidence_ids=result.evidence_ids,
                    )
        except ModelCallError as exc:
            return self._fail(turn_id, exc.code)
        except ModelConfigError:
            return self._fail(turn_id, "MODEL_CONFIG_INVALID")
        except LookupError:
            return self._fail(turn_id, "SKILL_NOT_FOUND")

    async def resume(self, approval_id: str) -> TurnOutcome:
        approval = self.repository.get_approval(approval_id)
        call = (
            self.repository.claim_approved_tool_call(approval_id)
            if approval.status.value == "approved"
            else self.repository.reject_approved_tool_call(approval_id)
        )
        if call is None:
            turn = self.repository.get_turn(approval.turn_id)
            return TurnOutcome(
                turn_id=turn.id,
                status=turn.status,
                proposed_call_count=turn.proposed_call_count,
            )
        if approval.status.value == "approved":
            result = await self.registry.invoke(
                skill_id=call.skill_id,
                skill_version=call.skill_version,
                allowed_tools=self.skills.get(
                    call.skill_id, call.skill_version
                ).allowed_tools,
                tool_name=call.tool_name,
                tool_version=call.tool_version,
                context=AgentToolContext(
                    conversation_id=call.conversation_id,
                    turn_id=call.turn_id,
                    call_id=call.id,
                ),
                arguments=call.arguments,
            )
            self.repository.complete_tool_call(call.id, result=result)
            content = sanitize_summary(
                result.model_dump(mode="json", warnings=False)
            )
            task_id = result.task_id
            evidence_ids = result.evidence_ids
        else:
            saved = self.repository.get_tool_call(call.id)
            content = saved.result_summary
            task_id = None
            evidence_ids = []
        self.repository.append_message(
            call.conversation_id,
            role=MessageRole.TOOL,
            content=json.dumps(content, ensure_ascii=False),
            turn_id=call.turn_id,
            tool_call_id=call.id,
            task_id=task_id,
            evidence_ids=evidence_ids,
        )
        self.repository.resume_turn(call.turn_id)
        return await self.run(call.turn_id)

    def _complete_final(
        self, turn_id: str, reply: AgentModelTurn
    ) -> TurnOutcome:
        turn = self.repository.get_turn(turn_id)
        if reply.response_kind == "unstructured":
            return self._fail(turn_id, "RESPONSE_METADATA_REQUIRED")
        if reply.response_kind == "research" and not reply.claims:
            return self._fail(turn_id, "CLAIMS_REQUIRED")
        bound = (turn.continuation or {}).get("bound_task_id")
        if bound:
            for claim in reply.claims:
                if not claim.task_id:
                    claim.task_id = bound
        evidence: dict[str, EvidenceDescriptor] = {}
        for task_id in {claim.task_id for claim in reply.claims}:
            if task_id:
                evidence.update(self.evidence_loader(task_id))
        errors = validate_assistant_claims(reply.claims, evidence=evidence)
        if errors:
            # Prefer delivering the assistant draft over failing the whole turn.
            # Downgrade invalid claims to pending so critiques / Q&A still surface.
            from .policy import ClaimLabel

            for claim in reply.claims:
                claim.label = ClaimLabel.PENDING
                claim.claims_reproduction_success = False
                # Keep evidence_ids for UI citations when present.
            errors = validate_assistant_claims(reply.claims, evidence=evidence)
            if errors:
                return self._fail(turn_id, errors[0].code)
        evidence_ids = sorted(
            {evidence_id for claim in reply.claims for evidence_id in claim.evidence_ids}
        )
        task_ids = {claim.task_id for claim in reply.claims}
        message = self.repository.append_message(
            turn.conversation_id,
            role=MessageRole.ASSISTANT,
            content=reply.content or "",
            turn_id=turn_id,
            task_id=next(iter(task_ids)) if len(task_ids) == 1 else None,
            evidence_ids=evidence_ids,
        )
        saved = self.repository.finish_turn(turn_id, status=TurnStatus.COMPLETED)
        self.repository.append_event(
            turn.conversation_id,
            ConversationEventType.ASSISTANT_COMPLETED,
            {
                "message_id": message.id,
                "message_seq": message.seq,
                "turn_id": turn_id,
            },
        )
        return TurnOutcome(
            turn_id=turn_id,
            status=saved.status,
            proposed_call_count=saved.proposed_call_count,
            assistant_message_id=message.id,
        )

    def _fail(self, turn_id: str, code: str) -> TurnOutcome:
        turn = self.repository.fail_turn(turn_id, error_code=code)
        from ..services.agent_failure_presentation import failure_presentation

        failure = failure_presentation(turn.id, code)
        self.repository.append_event(
            turn.conversation_id,
            ConversationEventType.TURN_FAILED,
            failure.model_dump(mode="json"),
        )
        return TurnOutcome(
            turn_id=turn.id,
            status=turn.status,
            proposed_call_count=turn.proposed_call_count,
            error_code=code,
        )

    def _model_messages(self, turn: Any) -> list[dict[str, Any]]:
        messages = self._messages(turn.conversation_id)
        bound = (turn.continuation or {}).get("bound_task_id")
        if not bound:
            return messages
        note = (
            f"This turn is bound to research task_id={bound}. "
            "Prefer this task_id for all tool calls unless the user explicitly names another."
        )
        return [{"role": "system", "content": note}, *messages]

    def _messages(self, conversation_id: str) -> list[dict[str, Any]]:
        messages, _cursor = self.repository.page_messages(
            conversation_id, limit=200
        )
        normalized: list[dict[str, Any]] = []
        for message in messages:
            provider_call_id: str | None = None
            if message.role is MessageRole.TOOL and message.tool_call_id:
                call = self.repository.get_tool_call(message.tool_call_id)
                provider_call_id = call.idempotency_key
                normalized.append(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": provider_call_id,
                                "type": "function",
                                "function": {
                                    "name": call.tool_name,
                                    "arguments": json.dumps(
                                        call.arguments, ensure_ascii=False
                                    ),
                                },
                            }
                        ],
                    }
                )
            normalized.append(
                {
                "role": message.role.value,
                "content": message.content,
                **(
                    {"tool_call_id": provider_call_id or message.tool_call_id}
                    if message.tool_call_id
                    else {}
                ),
                }
            )
        return normalized
