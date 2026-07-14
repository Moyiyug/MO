# M15 Agent Conversation Runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the durable M15 backend Agent conversation runtime with autonomous model tool-calling, typed service-only tools, approval/idempotency/audit guarantees, SSE replay, and bounded live-model verification.

**Architecture:** Persist conversations, turns, messages, tool calls, approvals, and ordered events in SQLite. `AgentTurnRuntime` runs a maximum-six-call model/tool loop; versioned skills restrict a typed registry, and a deterministic policy guard delegates permitted actions to existing domain services while preserving all task state, approval, and evidence gates.

**Tech Stack:** Python 3.13, FastAPI, Pydantic 2, SQLModel/SQLite, LiteLLM through the existing `ModelGateway`, sse-starlette, pytest/pytest-asyncio/httpx.

## Global Constraints

- Implements PRD F-016 and F-017; supplies backend contracts for P-010. Full Agent UI remains M16.
- Preserve R-001 through R-004: PlanMode before ExecuteMode, clarify uncertainty, evidence-backed non-pending claims, and approval before high-risk side effects.
- A model may propose calls but cannot access Repository, Adapter, shell, arbitrary URLs, credentials, or task transitions directly.
- Count every proposed tool call; stop after exactly six proposals per turn with `TOOL_CALL_LIMIT_REACHED`.
- Default tests are offline and use temporary SQLite. Live-model tests require marker, environment switch, configured tool-calling profile, and credentials.
- Never hardcode provider model names, base URLs, API keys, or tokens; never expose secrets, absolute paths, provider stacks, or raw sensitive arguments.
- Preserve unrelated worktree changes. Do not edit runtime database files or deleted screenshot assets.

## File map

- `models/agent.py`: public/domain schemas and enums for conversation runtime.
- `storage/agent_tables.py`: six M15 SQLModel tables, kept out of the already-large `tables.py`.
- `storage/agent_repository.py`: transactional mapping, sequence allocation, idempotency, approval CAS, and restart queries.
- `agents/skills/*.py`: immutable version-1 skill definitions and catalog.
- `agents/tools/contracts.py`: generic result/error models and tool definition protocol.
- `agents/tools/registry.py`: version lookup, schema validation, allowlist checks, sanitization, and handler dispatch.
- `agents/tools/domain_tools.py`: narrow service facades for the five tool groups.
- `agents/policy.py`: deterministic pre-execution policy and research-claim evidence validation.
- `agents/model_protocol.py`: normalized model action/result types and ModelGateway tool-calling bridge.
- `agents/runtime.py`: bounded autonomous loop and durable stop/resume behavior.
- `services/conversation_service.py`: API-facing transactions, active-turn exclusion, archive, submit, approve, and reconciliation.
- `services/conversation_event_bus.py`: persisted replay plus in-process wake-up notification.
- `routers/conversations.py`: typed conversation HTTP/SSE routes.

---

### Task 1: Conversation schemas and database tables

**Files:**
- Create: `apps/api/mo_api/models/agent.py`
- Create: `apps/api/mo_api/storage/agent_tables.py`
- Modify: `apps/api/mo_api/storage/db.py`
- Modify: `apps/api/mo_api/storage/tables.py`
- Test: `apps/api/mo_api/tests/unit/test_agent_models.py`

**Interfaces:**
- Produces: `ConversationStatus`, `MessageRole`, `TurnStatus`, `ToolCallStatus`, `ApprovalStatus`, `ConversationEventType`, `AgentToolError`, `AgentToolResult[T]`, conversation/message/turn/tool/approval/event DTOs.
- Produces tables: `ConversationTable`, `ConversationMessageTable`, `AgentTurnTable`, `AgentToolCallTable`, `AgentApprovalTable`, `ConversationEventTable`.

- [ ] **Step 1: Write failing schema/table tests**

```python
def test_agent_tool_result_requires_actionable_error():
    result = AgentToolResult[dict](
        ok=False, evidence_ids=[], requires_approval=False,
        error=AgentToolError(
            code="TASK_STATE_CONFLICT", message="Plan is not approved",
            resolution="Approve the plan before execution", retryable=False,
        ),
    )
    assert result.error.resolution.startswith("Approve")

def test_conversation_and_event_unique_constraints_are_registered():
    assert ConversationTable.__tablename__ == "conversations"
    assert ConversationEventTable.__tablename__ == "conversation_events"
```

- [ ] **Step 2: Verify RED**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_models.py -q`

Expected: FAIL because `mo_api.models.agent` and `agent_tables` do not exist.

- [ ] **Step 3: Implement exact enums and DTOs**

```python
class ConversationStatus(StrEnum):
    IDLE = "idle"
    RESPONDING = "responding"
    WAITING_USER = "waiting_user"
    FAILED = "failed"
    ARCHIVED = "archived"

class AgentToolError(BaseModel):
    code: str
    message: str
    resolution: str
    retryable: bool

T = TypeVar("T")
class AgentToolResult(BaseModel, Generic[T]):
    ok: bool
    data: T | None = None
    task_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    requires_approval: bool = False
    next_action: str | None = None
    error: AgentToolError | None = None
```

Add request/response DTOs with bounded strings and positive cursor/limit fields. Define unique constraints for `(conversation_id, seq)`, `(conversation_id, idempotency_key)` on user messages, `(turn_id, call_seq)`, `(conversation_id, seq)` on events, and approval decision keys. Store resume token hashes, not plaintext tokens.

- [ ] **Step 4: Register split tables before `create_all`**

In `storage/db.py`, import `agent_tables` beside the existing table registration. In `storage/tables.py`, do not duplicate M15 tables; extend `TaskRepository.delete_bundle` later only if a deliberate conversation-task cascade is added (M15 archive records must survive task deletion as audit links).

- [ ] **Step 5: Verify GREEN and commit**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_models.py -q`

Expected: PASS.

```powershell
git add apps/api/mo_api/models/agent.py apps/api/mo_api/storage/agent_tables.py apps/api/mo_api/storage/db.py apps/api/mo_api/tests/unit/test_agent_models.py
git commit -m "feat: add agent conversation domain models"
```

### Task 2: Durable agent repository and concurrency rules

**Files:**
- Create: `apps/api/mo_api/storage/agent_repository.py`
- Test: `apps/api/mo_api/tests/unit/test_agent_repository.py`

**Interfaces:**
- Consumes: Task 1 DTOs/tables.
- Produces: `AgentRepository`, `MessageIdempotencyConflict`, `ActiveTurnConflict`, `ApprovalDecisionConflict`.
- Key methods: `create_conversation`, `page_conversations`, `get_conversation`, `archive_conversation`, `accept_user_message`, `page_messages`, `append_event`, `list_events_since`, `record_tool_call`, `complete_tool_call`, `request_approval`, `decide_approval`, `finish_turn`, `list_recoverable_turns`.

- [ ] **Step 1: Write failing repository tests**

```python
def test_accept_user_message_is_idempotent_and_rejects_different_payload(engine):
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation()
        first = repo.accept_user_message(conversation.id, content="hello", idempotency_key="m-1")
        same = repo.accept_user_message(conversation.id, content="hello", idempotency_key="m-1")
        assert same.turn.id == first.turn.id
        with pytest.raises(MessageIdempotencyConflict):
            repo.accept_user_message(conversation.id, content="different", idempotency_key="m-1")

def test_approval_compare_and_swap_has_one_winner(engine):
    repo, approval = waiting_approval_fixture(engine)
    first = repo.decide_approval(approval.id, decision="approve", idempotency_key="d-1")
    same = repo.decide_approval(approval.id, decision="approve", idempotency_key="d-1")
    assert same.status == first.status == ApprovalStatus.APPROVED
    with pytest.raises(ApprovalDecisionConflict):
        repo.decide_approval(approval.id, decision="reject", idempotency_key="d-2")
```

Also test monotonic message/event/tool-call sequences, cursor pages, archive behavior, and two-session active-turn contention.

- [ ] **Step 2: Verify RED**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_repository.py -q`

Expected: FAIL because `AgentRepository` is missing.

- [ ] **Step 3: Implement transaction-safe repository operations**

Use SQLite conditional `UPDATE ... WHERE active_turn_id IS NULL` for turn acquisition and `UPDATE ... WHERE status='waiting_user'` for approval decisions. Use canonical SHA-256 input fingerprints to distinguish idempotent retries from conflicts. Allocate sequences inside a repository lock plus the database unique constraint; on collision rollback and retry a bounded three times.

```python
def accept_user_message(self, conversation_id: str, *, content: str,
                        idempotency_key: str) -> AcceptedMessage:
    fingerprint = canonical_fingerprint({"content": content})
    existing = self._message_by_key(conversation_id, idempotency_key)
    if existing:
        if existing.input_fingerprint != fingerprint:
            raise MessageIdempotencyConflict(idempotency_key)
        return self._accepted(existing)
    # CAS conversation idle/failed -> responding, then add message + turn + events
```

- [ ] **Step 4: Verify GREEN and commit**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_repository.py -q`

Expected: PASS, including concurrent-session tests.

```powershell
git add apps/api/mo_api/storage/agent_repository.py apps/api/mo_api/tests/unit/test_agent_repository.py
git commit -m "feat: persist agent conversations and turns"
```

### Task 3: Versioned skills and typed registry contracts

**Files:**
- Create: `apps/api/mo_api/agents/skills/__init__.py`
- Create: `apps/api/mo_api/agents/skills/catalog.py`
- Create: `apps/api/mo_api/agents/tools/__init__.py`
- Create: `apps/api/mo_api/agents/tools/contracts.py`
- Create: `apps/api/mo_api/agents/tools/registry.py`
- Test: `apps/api/mo_api/tests/unit/test_agent_skill_tool_registry.py`

**Interfaces:**
- Produces: `SkillDefinition`, `SkillCatalog`, `AgentToolDefinition[ArgsT, DataT]`, `AgentToolContext`, `AgentToolRegistry`.
- Stable skill IDs: `task-workflow`, `evidence-qa`, `literature-scout`, `research-design`, `report-critic`, all version `1`.

- [ ] **Step 1: Write failing catalog/registry tests**

```python
def test_initial_skill_versions_and_allowlists():
    catalog = build_skill_catalog()
    assert catalog.get("task-workflow", "1").allowed_tools == {
        "task_manage.create_task@1", "task_manage.get_task@1",
        "task_manage.list_tasks@1", "plan_manage.get_plan@1",
        "plan_manage.submit_clarifications@1", "plan_manage.approve_plan@1",
        "plan_manage.request_replan@1", "execution_manage.start_execution@1",
        "execution_manage.get_execution_status@1",
        "execution_manage.resolve_step_approval@1",
    }

def test_registry_rejects_invalid_args_before_handler_call():
    registry, handler, context = registry_fixture()
    result = asyncio.run(registry.invoke(
        skill_id="task-workflow", skill_version="1",
        tool_name="task_manage.get_task", tool_version="1",
        context=context, arguments={"task_id": ""},
    ))
    assert result.error.code == "INVALID_TOOL_ARGUMENTS"
    assert handler.calls == 0
```

- [ ] **Step 2: Verify RED**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_skill_tool_registry.py -q`

Expected: FAIL on missing packages.

- [ ] **Step 3: Implement immutable skill definitions and registry**

```python
class SkillDefinition(BaseModel, frozen=True):
    id: str
    version: str
    purpose: str
    allowed_tools: frozenset[str]
    stop_conditions: tuple[str, ...]
    response_rules: tuple[str, ...]

@dataclass(frozen=True)
class AgentToolDefinition(Generic[ArgsT, DataT]):
    name: str
    version: str
    args_model: type[ArgsT]
    data_model: type[DataT]
    risk: Literal["low", "medium", "high"]
    mutating: bool
    handler: Callable[[AgentToolContext, ArgsT], Awaitable[AgentToolResult[DataT]]]
```

Registry `invoke` must look up exact `name@version`, enforce skill allowlist, validate args, call the handler, validate the generic result, and convert only expected domain failures into stable `AgentToolError` objects.

- [ ] **Step 4: Add boundary assertion and sanitization tests**

Use AST inspection over `apps/api/mo_api/agents/tools` to reject imports from `mo_api.storage`, `mo_api.adapters`, `subprocess`, `os.system`, and sandbox runners. Add `sanitize_summary(value, max_chars=1000)` tests for key/token/path/trace redaction.

- [ ] **Step 5: Verify GREEN and commit**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_skill_tool_registry.py -q`

Expected: PASS.

```powershell
git add apps/api/mo_api/agents/skills apps/api/mo_api/agents/tools apps/api/mo_api/tests/unit/test_agent_skill_tool_registry.py
git commit -m "feat: add versioned agent skills and tool registry"
```

### Task 4: Service-only domain tools

**Files:**
- Create: `apps/api/mo_api/services/agent_research_facade.py`
- Create: `apps/api/mo_api/agents/tools/domain_tools.py`
- Modify: `apps/api/mo_api/services/report_service.py`
- Test: `apps/api/mo_api/tests/unit/test_agent_domain_tools.py`

**Interfaces:**
- Consumes existing `TaskService.create_task/get_task/list_tasks`, `PlanService.get_latest_plan/submit_clarifications/approve/replan`, `ExecutionService.start/approve_step`, artifact repositories through `AgentResearchFacade`, and `ReportService`/Report V3 regeneration.
- Produces: `build_agent_tool_registry(dependencies: AgentToolDependencies) -> AgentToolRegistry` with all five named tool groups and version-1 schemas.

- [ ] **Step 1: Write failing service bridge tests**

```python
async def test_create_task_tool_preserves_plan_mode(fake_dependencies):
    registry = build_agent_tool_registry(fake_dependencies)
    result = await registry.invoke(
        skill_id="task-workflow", skill_version="1",
        tool_name="task_manage.create_task", tool_version="1",
        context=tool_context("call-1"),
        arguments={"goal": "compare RAG systems", "repo_urls": []},
    )
    assert result.ok is True
    assert result.data["status"] == "PLANNING"

async def test_start_execution_returns_actionable_conflict_before_plan_approval(fake_dependencies):
    registry = build_agent_tool_registry(fake_dependencies)
    result = await registry.invoke(
        skill_id="task-workflow", skill_version="1",
        tool_name="execution_manage.start_execution", tool_version="1",
        context=tool_context("call-2"),
        arguments={"task_id": "unapproved-task", "idempotency_key": "exec-1"},
    )
    assert result.error.code == "TASK_STATE_CONFLICT"
    assert "approve" in result.error.resolution.lower()
```

Cover every registered handler, including evidence/artifact IDs, quality gates, report regeneration idempotency, and no direct storage/adapter imports.

- [ ] **Step 2: Verify RED**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_domain_tools.py -q`

Expected: FAIL because facades and handlers are absent.

- [ ] **Step 3: Implement narrow typed argument/data models and handlers**

Use one model per action, for example:

```python
class StartExecutionArgs(BaseModel):
    task_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1, max_length=128)

async def start_execution(ctx: AgentToolContext, args: StartExecutionArgs):
    try:
        status = await ctx.dependencies.execution.start(args.task_id)
        return AgentToolResult(ok=True, data={"status": status.value},
                               task_id=args.task_id, evidence_ids=[],
                               requires_approval=False)
    except ExecutionConflictError:
        return tool_error("TASK_STATE_CONFLICT", "Execution cannot start",
                          "Approve the current plan or resolve its blocker", False,
                          task_id=args.task_id)
```

Expose missing read operations through `AgentResearchFacade`; do not pass repository objects into Agent handlers. Add a small public `ReportService.get_quality_summary`/existing-service wrapper only if no current service method provides it.

- [ ] **Step 4: Verify GREEN and commit**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_domain_tools.py -q`

Expected: PASS for all tool definitions.

```powershell
git add apps/api/mo_api/services/agent_research_facade.py apps/api/mo_api/agents/tools/domain_tools.py apps/api/mo_api/services/report_service.py apps/api/mo_api/tests/unit/test_agent_domain_tools.py
git commit -m "feat: bridge agent tools to domain services"
```

### Task 5: ModelGateway native tool-calling contract

**Files:**
- Modify: `apps/api/mo_api/models/model.py`
- Modify: `apps/api/mo_api/adapters/model_gateway/gateway.py`
- Test: `apps/api/mo_api/tests/unit/test_model_gateway.py`

**Interfaces:**
- Produces: `ModelToolDefinition`, `ModelToolCall`, `ModelAssistantTurn`, `ModelGateway.complete_with_tools(...) -> ModelAssistantTurn`.
- Extends `select(..., need_tool_calling: bool = False)` and capability matching.

- [ ] **Step 1: Add failing capability and normalization tests**

```python
def test_select_requires_tool_calling_capability(store):
    gateway = ModelGateway(store)
    assert gateway.select(need_tool_calling=True).capabilities.tool_calling is True

@pytest.mark.asyncio
async def test_complete_with_tools_normalizes_litellm_response(monkeypatch, gateway, profile):
    response = await gateway.complete_with_tools(
        profile, [{"role": "user", "content": "show task"}],
        tools=[ModelToolDefinition(
            name="task_manage.get_task", description="Read one MO task",
            parameters={
                "type": "object", "properties": {"task_id": {"type": "string"}},
                "required": ["task_id"], "additionalProperties": False,
            },
        )],
    )
    assert response.tool_calls[0].name == "task_manage.get_task"
```

- [ ] **Step 2: Verify RED**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_model_gateway.py -q`

Expected: FAIL on missing `need_tool_calling` and `complete_with_tools`.

- [ ] **Step 3: Implement tool-capability routing and LiteLLM normalization**

Pass OpenAI-compatible `tools` and `tool_choice="auto"` through the existing LiteLLM call. Normalize `message.content` and `message.tool_calls[*].function.name/arguments`; parse arguments as JSON and leave schema validation to the registry. Preserve current retry and sanitized error behavior.

```python
async def complete_with_tools(self, profile, messages, *, tools,
                              max_tokens=1024, temperature=None, timeout=None):
    self._ensure_profile_capabilities(profile, need_tool_calling=True)
    response = await self._completion_response(
        profile, messages, tools=tools, tool_choice="auto",
        max_tokens=max_tokens, temperature=temperature, timeout=timeout,
    )
    return ModelAssistantTurn.from_litellm(response.choices[0].message)
```

Refactor `complete` to share `_completion_response` without changing its existing string-return contract.

- [ ] **Step 4: Verify GREEN and commit**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_model_gateway.py -q`

Expected: all existing and new ModelGateway tests PASS.

```powershell
git add apps/api/mo_api/models/model.py apps/api/mo_api/adapters/model_gateway/gateway.py apps/api/mo_api/tests/unit/test_model_gateway.py
git commit -m "feat: support typed model tool calls"
```

### Task 6: Deterministic policy and claim/evidence gate

**Files:**
- Create: `apps/api/mo_api/agents/policy.py`
- Test: `apps/api/mo_api/tests/unit/test_agent_policy.py`

**Interfaces:**
- Produces: `AgentPolicyGuard.evaluate(skill, tool, args, context) -> PolicyDecision` and `validate_assistant_claims(claims, evidence_lookup) -> list[AgentToolError]`.

- [ ] **Step 1: Write failing policy tests**

```python
def test_high_risk_call_stops_before_handler():
    decision = guard.evaluate(skill, high_risk_tool, args, context)
    assert decision.execute is False
    assert decision.requires_approval is True

def test_non_pending_claim_requires_resolvable_task_evidence():
    errors = validate_assistant_claims(
        [AgentResearchClaim(label="fact", text="X", evidence_ids=[])], lookup
    )
    assert errors[0].code == "EVIDENCE_REQUIRED"
```

Also cover pending claims, evidence from a different task, final strong recommendations, paid/network permissions, and call-budget accounting.

- [ ] **Step 2: Verify RED**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_policy.py -q`

Expected: FAIL because policy module is absent.

- [ ] **Step 3: Implement deterministic decisions**

```python
class PolicyDecision(BaseModel):
    execute: bool
    requires_approval: bool = False
    error: AgentToolError | None = None

def evaluate(self, skill, tool, args, context):
    if context.proposed_call_count >= 6:
        return denied(
            "TOOL_CALL_LIMIT_REACHED", "Tool call limit reached",
            "Ask the user to continue in a new turn", False,
        )
    if tool.qualified_name not in skill.allowed_tools:
        return denied(
            "TOOL_NOT_ALLOWED", "Tool is not allowed for this skill",
            "Select an allowed tool or ask for clarification", False,
        )
    if tool.risk == "high" or context.final_strong_recommendation:
        return PolicyDecision(execute=False, requires_approval=True)
    return PolicyDecision(execute=True)
```

Task state and permission decisions must delegate to service preconditions where available; policy must not recreate divergent transition rules.

- [ ] **Step 4: Verify GREEN and commit**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_policy.py -q`

Expected: PASS.

```powershell
git add apps/api/mo_api/agents/policy.py apps/api/mo_api/tests/unit/test_agent_policy.py
git commit -m "feat: enforce agent policy and evidence gates"
```

### Task 7: Bounded autonomous turn runtime

**Files:**
- Create: `apps/api/mo_api/agents/model_protocol.py`
- Create: `apps/api/mo_api/agents/runtime.py`
- Test: `apps/api/mo_api/tests/unit/test_agent_runtime.py`

**Interfaces:**
- Consumes repository, skills, registry, policy, and `ModelGateway.complete_with_tools`.
- Produces: `AgentTurnRuntime.run(turn_id) -> TurnOutcome` and `resume(turn_id, approval_id) -> TurnOutcome`.

- [ ] **Step 1: Write failing autonomous-loop tests**

```python
@pytest.mark.asyncio
async def test_runtime_composes_tools_then_persists_final_message(runtime, scripted_model):
    scripted_model.queue_tool("task_manage.get_task", {"task_id": "t1"})
    scripted_model.queue_tool("research_read.list_evidence", {"task_id": "t1"})
    scripted_model.queue_final("Evidence is incomplete", claims=[pending_claim])
    outcome = await runtime.run("turn-1")
    assert outcome.status == TurnStatus.COMPLETED
    assert outcome.proposed_call_count == 2

@pytest.mark.asyncio
async def test_six_invalid_proposals_stop_without_seventh_model_call(runtime, scripted_model):
    for index in range(6):
        scripted_model.queue_tool("unknown.tool", {"attempt": index})
    outcome = await runtime.run("turn-limit")
    assert outcome.error.code == "TOOL_CALL_LIMIT_REACHED"
    assert scripted_model.calls == 6
```

Add approval pause, rejected call continuation, invalid JSON arguments, nonexistent tool, model failure, evidence-gate rejection, completed-call reuse, and ambiguous-operation recovery tests.

- [ ] **Step 2: Verify RED**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_runtime.py -q`

Expected: FAIL because runtime is missing.

- [ ] **Step 3: Implement the exact bounded loop**

```python
async def run(self, turn_id: str) -> TurnOutcome:
    while True:
        turn = self.repo.get_turn(turn_id)
        if turn.proposed_call_count >= 6:
            return self._fail_limit(turn)
        reply = await self._next_model_turn(turn)
        if not reply.tool_calls:
            return self._persist_final(turn, reply)
        for proposed in reply.tool_calls:
            call = self.repo.record_tool_call(
                turn.id, proposed, increment_proposal_count=True,
            )
            decision = self.policy.evaluate(
                self.skills.get(turn.skill_id, turn.skill_version),
                self.registry.get(proposed.name, proposed.version),
                proposed.arguments, self._policy_context(turn, call),
            )
            if decision.requires_approval:
                return self._pause_for_approval(turn, call)
            result = await self.registry.invoke(
                skill_id=turn.skill_id, skill_version=turn.skill_version,
                tool_name=proposed.name, tool_version=proposed.version,
                context=self._tool_context(turn, call), arguments=proposed.arguments,
            )
            self.repo.complete_tool_call(call.id, result)
            if self.repo.get_turn(turn_id).proposed_call_count >= 6:
                return self._fail_limit(turn)
```

Persist state before model/tool boundaries. Do not automatically retry an ambiguous billable model call. Final assistant content passes claim validation before message persistence.

- [ ] **Step 4: Verify GREEN and commit**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_runtime.py -q`

Expected: PASS.

```powershell
git add apps/api/mo_api/agents/model_protocol.py apps/api/mo_api/agents/runtime.py apps/api/mo_api/tests/unit/test_agent_runtime.py
git commit -m "feat: run bounded autonomous agent turns"
```

### Task 8: Conversation service, event bus, and restart reconciliation

**Files:**
- Create: `apps/api/mo_api/services/conversation_event_bus.py`
- Create: `apps/api/mo_api/services/conversation_service.py`
- Modify: `apps/api/mo_api/main.py`
- Test: `apps/api/mo_api/tests/unit/test_conversation_service.py`
- Test: `apps/api/mo_api/tests/integration/test_agent_restart_recovery.py`

**Interfaces:**
- Produces: `ConversationService.create/list/get/archive/page_messages/submit_message/decide_approval/reconcile_startup`.
- Produces: `ConversationEventBus.publish` and async `stream(conversation_id, since)`.

- [ ] **Step 1: Write failing service and restart tests**

```python
@pytest.mark.asyncio
async def test_submit_retry_returns_same_turn(service):
    first = await service.submit_message(cid, MessageCreate(content="hi", idempotency_key="m1"))
    second = await service.submit_message(cid, MessageCreate(content="hi", idempotency_key="m1"))
    assert second.turn_id == first.turn_id

@pytest.mark.asyncio
async def test_rebuilt_service_keeps_waiting_approval_and_does_not_rerun_call(engine):
    service_a, fake_handler, conversation_id, approval_id = paused_service_fixture(engine)
    service_b = rebuild_conversation_service(engine, fake_handler)
    await service_b.reconcile_startup()
    await service_b.decide_approval(
        conversation_id, approval_id,
        ApprovalDecision(decision="approve", idempotency_key="decision-1"),
    )
    assert fake_handler.calls == 1
```

- [ ] **Step 2: Verify RED**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_conversation_service.py apps/api/mo_api/tests/integration/test_agent_restart_recovery.py -q`

Expected: FAIL because service/event bus do not exist.

- [ ] **Step 3: Implement service orchestration and reconciliation**

`submit_message` accepts/persists synchronously then schedules the runtime, returning an accepted turn state. Keep task scheduling as a cache only; database turn status is authoritative. `decide_approval` uses approval CAS and calls runtime resume only for the winning approved decision. `reconcile_startup` retains waiting turns, marks ambiguous model calls failed, and schedules only explicitly safe recoverable turns.

Register `conversation_service` on `app.state` during lifespan and call `await reconcile_startup()` after existing execution reconciliation.

- [ ] **Step 4: Verify GREEN and commit**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_conversation_service.py apps/api/mo_api/tests/integration/test_agent_restart_recovery.py -q`

Expected: PASS.

```powershell
git add apps/api/mo_api/services/conversation_event_bus.py apps/api/mo_api/services/conversation_service.py apps/api/mo_api/main.py apps/api/mo_api/tests/unit/test_conversation_service.py apps/api/mo_api/tests/integration/test_agent_restart_recovery.py
git commit -m "feat: orchestrate durable agent conversations"
```

### Task 9: Typed conversation API and SSE replay

**Files:**
- Create: `apps/api/mo_api/routers/conversations.py`
- Modify: `apps/api/mo_api/routers/__init__.py`
- Modify: `apps/api/mo_api/main.py`
- Modify: `apps/api/mo_api/tests/conftest.py`
- Test: `apps/api/mo_api/tests/integration/test_conversations_api.py`
- Test: `apps/api/mo_api/tests/integration/test_conversation_sse.py`

**Interfaces:**
- Exposes the eight `/api/conversations` routes from the design.
- Maps missing resources to 404, active/idempotency conflicts to 409, invalid bodies to 422, and model failures to sanitized 502.

- [ ] **Step 1: Write failing route tests**

```python
async def test_conversation_api_happy_path(client):
    created = await client.post("/api/conversations", json={})
    assert created.status_code == 201
    cid = created.json()["id"]
    sent = await client.post(
        f"/api/conversations/{cid}/messages",
        json={"content": "show my tasks", "idempotency_key": "m-1"},
    )
    assert sent.status_code == 202
    messages = await client.get(f"/api/conversations/{cid}/messages")
    assert messages.json()["items"][0]["role"] == "user"
```

Test archive, pagination, missing IDs, concurrent submit 409, idempotency conflict, approve/reject, `waiting_user` reason/impact/actions, and response secret/path scanning.

- [ ] **Step 2: Write failing SSE replay tests**

Seed events with seq 1-4, request `events?since=2`, and assert only 3-4 arrive in order with stable IDs. Reconnect with the last ID and assert no duplicates.

- [ ] **Step 3: Verify RED**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_conversations_api.py apps/api/mo_api/tests/integration/test_conversation_sse.py -q`

Expected: FAIL with 404 routes.

- [ ] **Step 4: Implement router and dependency overrides**

Use `APIRouter(prefix="/api/conversations", tags=["conversations"])`, explicit `response_model`, 201/202/204 statuses, and `EventSourceResponse`. SSE first yields persisted events after `since`, then waits on the event bus; each event uses its sequence as SSE `id`.

Update test fixtures so the autonomous runtime uses a scripted fake gateway by default and never calls a real provider.

- [ ] **Step 5: Verify GREEN and commit**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_conversations_api.py apps/api/mo_api/tests/integration/test_conversation_sse.py -q`

Expected: PASS.

```powershell
git add apps/api/mo_api/routers/conversations.py apps/api/mo_api/routers/__init__.py apps/api/mo_api/main.py apps/api/mo_api/tests/conftest.py apps/api/mo_api/tests/integration/test_conversations_api.py apps/api/mo_api/tests/integration/test_conversation_sse.py
git commit -m "feat: expose agent conversation api and events"
```

### Task 10: Approval integration against real task services

**Files:**
- Test: `apps/api/mo_api/tests/integration/test_agent_task_bridge.py`
- Test: `apps/api/mo_api/tests/integration/test_agent_approval_flow.py`
- Modify: `apps/api/mo_api/agents/tools/domain_tools.py`
- Modify: `apps/api/mo_api/services/conversation_service.py`

**Interfaces:**
- Proves end-to-end F-016/F-017 behavior using real MO services with mocked models/upstreams.

- [ ] **Step 1: Add failing task-bridge tests**

```python
async def test_agent_created_task_stays_planning(client):
    conversation_id = await create_scripted_agent_conversation(
        client, tool="task_manage.create_task",
        arguments={"goal": "compare RAG systems", "repo_urls": []},
    )
    task_id = await wait_for_tool_task_id(client, conversation_id)
    task = await client.get(f"/api/tasks/{task_id}")
    assert task.json()["status"] == "PLANNING"

async def test_agent_cannot_execute_unapproved_plan(client):
    conversation_id = await create_scripted_agent_conversation(
        client, tool="execution_manage.start_execution",
        arguments={"task_id": "unapproved-task", "idempotency_key": "exec-1"},
    )
    tool_result = await wait_for_tool_result(client, conversation_id)
    assert tool_result["error"]["code"] == "TASK_STATE_CONFLICT"
```

- [ ] **Step 2: Add failing approval exactly-once tests**

Use a high-risk fixture handler with a durable counter. Assert proposal returns `requires_approval=true` before counter change, rejection keeps zero, approval changes to one, and duplicate approval with the same decision key remains one.

- [ ] **Step 3: Connect approval identity to the original tool call**

In `domain_tools.py`, pass `AgentToolContext.call_id` as the downstream mutation idempotency key. In `conversation_service.py`, reuse the persisted `AgentToolCall.idempotency_key` on approval resume and return the existing completed result when the call is already terminal. Do not generate a new mutation key during resume.

- [ ] **Step 4: Verify RED then GREEN**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_agent_task_bridge.py apps/api/mo_api/tests/integration/test_agent_approval_flow.py -q`

Expected before fixes: focused assertion failures. Expected after fixes: PASS with zero external network calls.

- [ ] **Step 5: Commit**

```powershell
git add apps/api/mo_api/tests/integration/test_agent_task_bridge.py apps/api/mo_api/tests/integration/test_agent_approval_flow.py apps/api/mo_api/agents/tools/domain_tools.py apps/api/mo_api/services/conversation_service.py
git commit -m "test: verify agent task and approval boundaries"
```

### Task 11: Bounded real-model tool-calling lane

**Files:**
- Modify: `apps/api/mo_api/config.py`
- Modify: `.env.example`
- Modify: `pytest.ini`
- Modify: `apps/api/mo_api/tests/conftest.py`
- Create: `apps/api/mo_api/tests/integration/test_agent_live_model.py`

**Interfaces:**
- Adds `MO_RUN_AGENT_LIVE_MODEL_TESTS` (default false) and reuses configured ModelGateway profiles.
- Verifies all conversation/SSE/approval endpoints through the real FastAPI application,
  SQLite repositories, services, and runtime while external research upstreams stay isolated.
- Runs a bounded DeepSeek-backed matrix through the unified ModelGateway for representative
  skill/tool groups: read, task creation (remaining in PlanMode), approval pause/reject,
  approval resume, and final response. Safe local fixture handlers are used for dangerous
  effects; the model never receives Repository, Adapter, shell, arbitrary-network, or secret access.
- Caps each live scenario at three model calls and the complete live matrix at twelve calls.

- [ ] **Step 1: Write opt-in/skipping and bounded-call test**

```python
@pytest.mark.live_model
@pytest.mark.asyncio
async def test_live_agent_feature_matrix(live_agent_api):
    if not get_settings().run_agent_live_model_tests:
        pytest.skip("set MO_RUN_AGENT_LIVE_MODEL_TESTS=1")
    outcomes = await live_agent_api.run_feature_matrix()
    assert {item.feature for item in outcomes} == {
        "read", "task_create", "approval_reject", "approval_resume", "final"
    }
    assert all(item.http_api_verified for item in outcomes)
    assert live_agent_api.model_call_count <= 12
```

The fixture registry exposes a least-privilege subset of the production typed contracts.
It performs no arbitrary network, shell, clone, download, install, or paid upstream
research call. Task creation uses the real TaskService and must remain `PLANNING`.

- [ ] **Step 2: Verify default lane skips**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_agent_live_model.py -q`

Expected: `1 skipped` when the opt-in environment variable is unset.

- [ ] **Step 3: Implement settings/fixture isolation and credential-safe assertions**

Add `run_agent_live_model_tests: bool = False` with env alias `MO_RUN_AGENT_LIVE_MODEL_TESTS`. For a marked live test, disable only the ModelGateway fake; retain temporary SQLite and all adapter mocks. Select with `need_tool_calling=True`. Scan captured output and API errors for `api_key`, `token`, `base_url`, drive-letter paths, and traceback markers.

- [ ] **Step 4: Run approved live lane when configuration is available**

Run:

```powershell
$env:MO_RUN_AGENT_LIVE_MODEL_TESTS='1'
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_agent_live_model.py -m live_model -q
```

Expected: the complete bounded matrix passes. If no configured tool-calling profile/key
exists, record the explicit skip/config error and do not claim live verification.

- [ ] **Step 5: Commit**

```powershell
git add apps/api/mo_api/config.py .env.example pytest.ini apps/api/mo_api/tests/conftest.py apps/api/mo_api/tests/integration/test_agent_live_model.py
git commit -m "test: add bounded live agent tool-calling lane"
```

### Task 12: Documentation, regression, and completion audit

**Files:**
- Modify: `README.md`
- Modify: `docs/context/MO_PRD.md`
- Modify: `docs/context/MO_Tech.md`
- Modify: `docs/context/MO_Backend.md`
- Modify: `docs/context/MO_Frontend.md`
- Modify: `docs/context/MO_DevPlan.md`
- Modify: `docs/context/MO_Backend_Testing.md`
- Create: `apps/api/mo_api/tests/unit/test_agent_architecture_boundaries.py`

**Interfaces:**
- Documents final API/tool/skill versions, default/offline and live commands, test evidence, M15 completion, and M16 UI boundary.

- [ ] **Step 1: Add architecture/contract audit tests**

Assert all 18 action schemas appear in the registry, every mutating tool requires an idempotency key, tool modules have no forbidden imports, all public errors include resolution/retryable, and the OpenAPI document exposes exactly the eight conversation routes with response models.

- [ ] **Step 2: Run the complete M15 focused suite**

Run:

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_models.py apps/api/mo_api/tests/unit/test_agent_repository.py apps/api/mo_api/tests/unit/test_agent_skill_tool_registry.py apps/api/mo_api/tests/unit/test_agent_domain_tools.py apps/api/mo_api/tests/unit/test_agent_policy.py apps/api/mo_api/tests/unit/test_agent_runtime.py apps/api/mo_api/tests/unit/test_conversation_service.py apps/api/mo_api/tests/unit/test_agent_architecture_boundaries.py apps/api/mo_api/tests/integration/test_conversations_api.py apps/api/mo_api/tests/integration/test_conversation_sse.py apps/api/mo_api/tests/integration/test_agent_restart_recovery.py apps/api/mo_api/tests/integration/test_agent_task_bridge.py apps/api/mo_api/tests/integration/test_agent_approval_flow.py -q
```

Expected: all focused deterministic tests PASS, no network or paid calls.

- [ ] **Step 3: Run full default backend regression**

Run: `apps\api\.venv\Scripts\python.exe -m pytest -q`

Expected: all tests PASS; only explicitly gated live tests may be skipped; no warnings introduced.

- [ ] **Step 4: Update documentation with measured evidence**

Document schemas, API paths, five skill versions, five tool groups, six-call stop, approval/restart semantics, and exact observed focused/full/live results. Mark M15 complete only after Steps 2-3 pass. Keep P-010 UI and M16 routes explicitly planned.

- [ ] **Step 5: Run completion searches**

Run:

```powershell
rg -n "M15|F-016|F-017|MO_RUN_AGENT_LIVE_MODEL_TESTS" README.md .env.example docs/context apps/api/mo_api
rg -n "Repository|Adapter|subprocess|os\.system|shell" apps/api/mo_api/agents/tools apps/api/mo_api/agents/skills
git diff --check
git status --short
```

Expected: documentation and code IDs align; no forbidden Agent imports; diff check clean; unrelated pre-existing changes remain untouched.

- [ ] **Step 6: Commit final docs and audit**

```powershell
git add README.md .env.example docs/context/MO_PRD.md docs/context/MO_Tech.md docs/context/MO_Backend.md docs/context/MO_Frontend.md docs/context/MO_DevPlan.md docs/context/MO_Backend_Testing.md apps/api/mo_api/tests/unit/test_agent_architecture_boundaries.py
git commit -m "docs: complete M15 agent runtime milestone"
```
