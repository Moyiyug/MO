# M15 Agent Conversation and Skill/Tool Runtime Design

Date: 2026-07-12

Status: approved for implementation planning

PRD: F-016, F-017; backend contract support for P-010

Safety invariants: R-001, R-002, R-003, R-004

## 1. Objective and scope

M15 adds a durable backend Agent conversation runtime. A model may autonomously select and compose versioned skills and typed tools, while deterministic server-side controls remain the final authority for validation, task state, approvals, evidence, idempotency, and audit.

M15 delivers:

- persistent conversations, messages, turns, tool calls, approvals, and ordered events;
- conversation CRUD, message submission, approval resume, and SSE replay APIs;
- an autonomous model/tool loop with a maximum of six tool calls per turn;
- five versioned skills and five typed domain tool groups;
- service-only bridges to the existing task, plan, execution, evidence, artifact, and Report V3 capabilities;
- durable approval, idempotency, restart recovery, actionable errors, and audit records;
- deterministic offline tests plus an explicitly enabled, bounded live-model test lane.

M15 does not deliver the full Agent conversation UI, route migration, or dual-workbench frontend. Those remain M16. M15 exposes stable typed contracts needed by P-010 without claiming the page is implemented.

## 2. Considered approaches

### 2.1 Model-first routing with deterministic fallback

The model proposes skills and tools, while rules validate and can fall back to safe routing. This is balanced and predictable, but limits the model's ability to compose longer tool sequences.

### 2.2 Fully deterministic routing

Keywords and task state select a fixed skill/tool path. This is cheap and easy to test, but handles paraphrases, compound requests, and multi-turn research intent poorly. The rule set would grow quickly.

### 2.3 Autonomous model tool-calling with registry enforcement

The model selects and composes tools. The registry, policy guard, Pydantic schemas, task state machine, approval gates, and evidence validator decide whether each proposed call may run. This approach was selected by the user.

The model has planning freedom but no direct authority over repositories, adapters, shell, arbitrary URLs, secrets, task transitions, or side effects.

## 3. Architecture

```text
Conversation API / SSE
        |
ConversationService
        |
AgentTurnRuntime
        |
ModelGateway (autonomous skill/tool selection)
        |
SkillRuntime + AgentToolRegistry
        |
AgentPolicyGuard
  |-- skill tool allowlist
  |-- Pydantic input validation
  |-- maximum six tool calls per turn
  |-- task state and permission checks
  |-- R-001/R-004 approval checks
  `-- R-003 claim/evidence validation
        |
Existing domain services
  |-- TaskService
  |-- PlanService
  |-- ExecutionService
  |-- EvidenceService
  |-- research artifact services
  `-- Report V3 services
```

### 3.1 Component responsibilities

`ConversationService` owns public conversation operations, transactional boundaries, active-turn exclusion, idempotent message submission, archive behavior, and DTO assembly.

`AgentTurnRuntime` owns the bounded model/tool loop. It persists progress before externally meaningful boundaries, stops on approval, failure, completion, or the six-call limit, and never treats model text as proof that a tool ran.

`SkillRuntime` loads immutable, versioned skill definitions. A definition states its purpose, allowed tools, stopping conditions, and response rules. Skill content contains no secrets or storage/adapter code.

`AgentToolRegistry` registers stable tool name/version pairs, Pydantic argument/result models, risk metadata, allowed service dependency, and handler. It does not expose a public generic tool-execution HTTP endpoint.

`AgentPolicyGuard` validates every proposed call before execution. It enforces the selected skill's allowlist, schema, task state, permissions, approval requirements, tool-call budget, and evidence requirements.

The existing services remain the truth source for task transitions and side effects. Agent code cannot reproduce or bypass their state-machine logic.

## 4. Persistent domain model

### 4.1 Conversation

Stores `id`, optional title, `status`, last message/event sequence, active turn ID, timestamps, and archive timestamp. Status is one of `idle | responding | waiting_user | failed | archived` and is independent of `TaskStatus`.

### 4.2 ConversationMessage

Stores `id`, conversation ID, server-assigned sequence, `user | assistant | tool | system` role, sanitized content, optional turn/tool-call links, task/evidence links, client idempotency key, and timestamp. The pair `(conversation_id, idempotency_key)` is unique for submitted user messages.

### 4.3 AgentTurn

Stores the durable unit of work for one user message: state, selected skill/version, tool-call count, model operation state, last safe continuation point, error code, and timestamps. Persisting turns separately makes restart behavior and active-turn exclusion explicit.

### 4.4 AgentToolCall

Stores skill/tool name and version, call sequence, sanitized argument summary and canonical argument fingerprint, status, result summary, task/evidence links, latency, approval link, error code, idempotency key, and timestamps. Raw secrets and unbounded model payloads are not stored.

### 4.5 AgentApproval

Stores tool-call and conversation/turn ownership, reason, impact, required action, risk, status, a one-use resume token hash, decision idempotency key, and requested/resolved timestamps. Approval state is durable and conditional updates select a single winner for approve/reject.

### 4.6 ConversationEvent

Stores a monotonically increasing per-conversation sequence, event type, sanitized payload, and timestamp. Events cover message accepted, turn status, model status, tool proposed/running/completed/failed, waiting user, assistant delta/completed, and terminal failure.

## 5. Turn data flow

### 5.1 Normal flow

1. The client submits a user message with an idempotency key.
2. One transaction writes the message, creates the turn, sets the conversation to `responding`, and emits ordered events.
3. The runtime gives the model conversation context, versioned skill descriptions, and only the registered tool schemas allowed for autonomous selection.
4. A proposed tool call is persisted before execution and passed through the policy guard.
5. A permitted read-only or non-blocked call invokes an existing service and returns a validated `AgentToolResult`.
6. The tool result is persisted and returned to the model.
7. Steps 3-6 repeat until the model produces a final response, a stop condition occurs, or six tool calls have been proposed.
8. The final assistant message and terminal events are persisted, then the conversation returns to `idle`.

Tool-call budget counts proposed calls, including invalid or denied calls, so a model cannot evade the limit by repeatedly emitting malformed requests.

### 5.2 Approval flow

1. The guard identifies that a proposed action requires approval under task state/permissions or R-004.
2. The service persists the blocked tool call and approval, emits `waiting_user`, and sets the conversation to `waiting_user` before any side effect.
3. Approval resumes the same turn using a durable one-use token and a decision idempotency key.
4. A conditional update selects the single approval winner. The approved call executes at most once using its existing tool-call idempotency key.
5. Rejection records a non-executed result and lets the model produce an alternative or explanatory reply.

### 5.3 Restart and ambiguous operations

- `waiting_user` remains waiting after restart.
- completed tool calls are reused and never rerun.
- message and approval retries with the same idempotency key return the original outcome.
- a model or external call left in an ambiguous potentially billable state is not automatically replayed. The turn becomes failed with `AMBIGUOUS_RECOVERY` and an actionable next step.
- read-only deterministic calls may be retried only when their registered policy explicitly permits it.
- application startup reconciliation repairs incomplete status/event projection without inventing successful tool results.

## 6. API contract

The API follows the PRD paths:

```text
POST   /api/conversations
GET    /api/conversations
GET    /api/conversations/{conversation_id}
DELETE /api/conversations/{conversation_id}
GET    /api/conversations/{conversation_id}/messages
POST   /api/conversations/{conversation_id}/messages
GET    /api/conversations/{conversation_id}/events?since=N
POST   /api/conversations/{conversation_id}/approvals/{approval_id}
```

`DELETE` archives instead of erasing audit history. Lists use stable cursor pagination. Message submission requires an idempotency key and returns the accepted message/turn state. SSE replays ordered persisted events after `since` and then tails new events.

The API never exposes an unrestricted `POST /tools/{name}` endpoint. Tool execution is internal to a conversation turn.

## 7. Skills

All initial skills use version `1` and are immutable once released.

- `task-workflow@1`: create, explain, and advance fixed research tasks without bypassing PlanMode.
- `evidence-qa@1`: answer from persisted evidence/artifacts and make evidence gaps explicit.
- `literature-scout@1`: plan literature/web discovery; stop for required network, paid-call, or write approval.
- `research-design@1`: transform questions, evidence, and constraints into hypotheses and experiment plans.
- `report-critic@1`: inspect report versions, quality gates, contradictions, coverage, and actionability without bypassing confirmation gates.

The model may choose and transition between skills within a turn only through an explicit persisted selection. Each selected skill restricts the visible/allowed tool set. A skill mismatch or missing information ends in clarification rather than guessed execution.

## 8. Typed tool groups

### 8.1 task_manage

- `create_task`
- `get_task`
- `list_tasks`

Creating a task uses `TaskService` and leaves it in `PLANNING`.

### 8.2 plan_manage

- `get_plan`
- `submit_clarifications`
- `approve_plan`
- `request_replan`

All mutations reuse `PlanService` and existing task transition checks.

### 8.3 execution_manage

- `start_execution`
- `get_execution_status`
- `resolve_step_approval`

Execution cannot start before plan approval. Existing durable execution leases, interrupts, and approval rules remain authoritative.

### 8.4 research_read

- `list_evidence`
- `get_artifacts`
- `get_artifact_version`
- `compare_artifact_versions`

These are typed read-only projections over existing services/repositories exposed through a service facade. They preserve task ownership, provenance, claim labels, and evidence strength.

### 8.5 report_manage

- `get_report`
- `get_quality`
- `request_regeneration`
- `confirm_report`

Report writes reuse Report V3 orchestration/regeneration services. Critical evidence gates cannot be overridden by the Agent.

### 8.6 Shared result envelope

Every tool returns a validated generic `AgentToolResult[T]` with:

```text
ok
data
task_id
evidence_ids
requires_approval
next_action
error { code, message, resolution, retryable }
```

Tool schemas include a stable name, version, input model, output data model, risk metadata, mutation flag, idempotency requirements, and allowed skill IDs.

## 9. Safety and evidence rules

- Agent tools depend on services/facades, never repositories, adapters, shell runners, arbitrary URL clients, or secrets.
- A model tool proposal is not an executed result. Only a completed audited handler result may be described as completed.
- Mutating calls always have idempotency keys. High-risk calls stop before side effects with `requires_approval=true`.
- The model cannot approve its own call or synthesize a resume token.
- Assistant research claims are structured and validated. Non-pending claims require resolvable evidence IDs belonging to the relevant task.
- Navigation, status explanations, and clarification questions are not forced into fake research claims.
- Errors and audit summaries are sanitized and bounded. They never expose keys, tokens, base URLs, absolute local paths, raw stack traces, or complete sensitive arguments.
- No run log means no reproduction-success claim.

## 10. Error contract

Stable errors include:

- `INVALID_TOOL_ARGUMENTS`: Pydantic validation failed; the model may correct the request.
- `TOOL_NOT_ALLOWED`: selected skill may not call the tool.
- `TOOL_NOT_FOUND`: the proposed name/version is not registered.
- `TASK_STATE_CONFLICT`: existing task state rejects the action.
- `APPROVAL_REQUIRED`: no side effect occurred; the turn is waiting for the user.
- `TURN_ALREADY_RUNNING`: the conversation already has an active turn; HTTP 409.
- `IDEMPOTENCY_CONFLICT`: a reused key has different canonical input.
- `TOOL_CALL_LIMIT_REACHED`: six proposed calls were consumed; progress is saved and user continuation is required.
- `MODEL_CAPABILITY_MISSING`: no configured profile supports the required tool-calling capability.
- `MODEL_CALL_FAILED`: sanitized provider failure with retry guidance.
- `EVIDENCE_REQUIRED`: a non-pending research claim lacks valid evidence.
- `AMBIGUOUS_RECOVERY`: a potentially billable or side-effecting operation cannot be safely replayed.

Each public error includes an actionable resolution and retryability flag. HTTP mapping remains 404 for missing resources, 409 for state/idempotency conflicts, 422 for invalid request bodies, 502 for model failure, and generic sanitized 500 for unexpected failures.

## 11. Testing strategy

Implementation follows TDD. Tests use temporary SQLite and isolated runtime/checkpoint paths.

### 11.1 Deterministic default lane

The default suite mocks ModelGateway and all upstream/network services. It covers:

1. models and repositories: schemas, sequence allocation, pagination, archive, concurrent writes, and idempotency conflicts;
2. registry and policy: Pydantic validation, version lookup, skill allowlists, service-only boundaries, result envelopes, and sanitization;
3. five skill definitions: allowed tools, stopping conditions, and immutable versions;
4. autonomous loop: compound tool use, invalid calls, denied calls, model failure, six-call stop, and evidence validation;
5. approvals: no pre-approval side effect, approve exactly once, reject without execution, and duplicate decision stability;
6. task bridge: created tasks remain `PLANNING`, unapproved execution is rejected, and Report V3 gates remain authoritative;
7. API: create/list/detail/archive, messages, pagination, approval, 404/409/422, and idempotent retry;
8. SSE: strict ordering, `since` replay, duplicate avoidance, and reconnect behavior;
9. restart: service reconstruction preserves waiting approval and reuses completed calls;
10. audit/security: task/evidence links resolve and errors contain no secret, absolute path, or stack trace.

### 11.2 Explicit live-model lane

The user approved adding real execution tests. Live tests remain excluded by default and require all of:

- an explicit pytest marker such as `live_model`;
- an environment switch dedicated to M15 live tests;
- a configured ModelGateway profile with `tool_calling` and required text/reasoning capabilities;
- valid credentials supplied only through the existing profile/env mechanism.

The initial lane is bounded to a small, documented number of model calls and only safe fixture-backed tools. It verifies that the real provider can emit a valid registered tool call, consume a typed tool result, and produce a final response. A separate approval scenario may propose a mutating action but must use fixture services and assert that no real external side effect occurs before approval.

The live lane must not print profile content, model name, key, base URL, raw arguments, or provider stack traces. It must not clone repositories, browse the web, install dependencies, run shell commands, or call paid upstream research adapters. Any expansion of those actions requires a separate explicit approval.

## 12. Documentation and configuration

Implementation will update:

- OpenAPI models/routes through typed FastAPI schemas;
- `README.md` with M15 capabilities, API usage, default offline tests, and explicit live-test instructions;
- `.env.example` only for new non-secret switches/settings;
- all six `docs/context/` files so current/planned statements and test evidence remain accurate;
- `MO_DevPlan.md` to mark M15 complete only after the completion audit passes.

No provider model name, base URL, API key, or token is hardcoded in business logic.

## 13. Definition of done

M15 is complete only when current-state evidence proves all of the following:

- F-016 and F-017 backend requirements are implemented and API contracts are typed;
- all five skills and five tool groups are versioned, validated, documented, and tested;
- conversations can create, query, and advance fixed tasks without bypassing R-001 through R-004;
- message submission, tool calls, approvals, events, and resume are durable and idempotent;
- restart and SSE reconnect tests prove ordered recovery without duplicate side effects;
- every mutating call is auditable and high-risk calls stop before side effects;
- research claims obey R-003 and tool/report errors remain actionable and sanitized;
- M15 focused deterministic tests and the full default backend test suite pass;
- the approved bounded live-model lane is implemented and run when the required environment/profile are available; otherwise it remains an explicit, documented skip and is not used to support an unverified success claim;
- README and the six context documents match the implementation;
- full Agent UI remains clearly assigned to M16 rather than falsely reported as complete.
