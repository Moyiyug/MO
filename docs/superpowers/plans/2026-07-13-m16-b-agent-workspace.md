# M16-B Agent Workspace Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the persistent Agent conversation workspace at `/agent/new` and `/agent/:conversationId`, including streaming, typed tool cards, approval recovery, canonical task/evidence links, and mobile drawers.

**Architecture:** Conversation REST resources remain in TanStack Query; a dedicated stream controller projects SSE deltas and then reconciles persisted messages. Zustand stores composer drafts and open-card/drawer UI only. Agent actions link to fixed Task routes and never reproduce the task state machine in chat.

**Tech Stack:** React 19, TypeScript 6, React Router 7, TanStack Query 5, Zustand 5, EventSource, Motion 12, Testing Library, Vitest.

## Global Constraints

- Requires the completed M16-A interfaces: `routePaths`, object routes, GlobalShell, and AgentLayout.
- Implements F-016, F-017, P-010, R-001 through R-004.
- Message and approval mutations always include idempotency keys.
- Conversation state and message order come from the backend; no optimistic tool success.
- Agent SSE and Task SSE remain separate.
- Raw arguments, secrets, absolute paths, and stack traces are never rendered.
- Tests use mocked HTTP/EventSource only; no model, network, or tool side effect.

---

### Task 1: Mirror the M15 Agent contracts

**Files:**
- Create: `apps/web/src/types/agent.ts`
- Modify: `apps/web/src/types/index.ts`
- Test: `apps/web/src/types/agent.test.ts`

**Interfaces:**
- Produces: `Conversation`, `ConversationMessage`, `AgentTurn`, `AgentToolCall`, `AgentApproval`, `ConversationEvent`, page types, request/response types, and all M15 status unions.

- [ ] **Step 1: Write failing schema-shape tests**

Create fixture objects matching `apps/api/mo_api/models/agent.py` and use `satisfies` to assert exact required fields. Add runtime assertions for status arrays:

```ts
expect(CONVERSATION_STATUSES).toEqual([
  'idle', 'responding', 'waiting_user', 'failed', 'archived',
])
```

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/types/agent.test.ts`

Expected: FAIL because Agent types do not exist.

- [ ] **Step 3: Implement exact TypeScript mirrors**

Define string unions for conversation, message role, turn, tool-call, approval, and event status. Define:

```ts
export interface ConversationMessage {
  id: string
  conversation_id: string
  seq: number
  role: 'user' | 'assistant' | 'tool' | 'system'
  content: string
  turn_id: string | null
  tool_call_id: string | null
  task_id: string | null
  evidence_ids: string[]
  idempotency_key: string | null
  input_fingerprint: string | null
  created_at: string
}
```

Mirror the remaining fields exactly; do not rename snake_case response properties.

- [ ] **Step 4: Verify types**

Run: `npm.cmd exec vitest run src/types/agent.test.ts`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add apps/web/src/types/agent.ts apps/web/src/types/agent.test.ts apps/web/src/types/index.ts
git commit -m "feat(web): mirror M15 Agent contracts"
```

---

### Task 2: Add conversation API hooks and idempotency helpers

**Files:**
- Create: `apps/web/src/lib/idempotencyKey.ts`
- Test: `apps/web/src/lib/idempotencyKey.test.ts`
- Create: `apps/web/src/api/conversations.ts`
- Test: `apps/web/src/api/conversations.test.ts`
- Modify: `apps/web/src/api/client.ts`
- Test: `apps/web/src/api/client.test.ts`

**Interfaces:**
- Produces: `createIdempotencyKey(scope)`, `conversationKeys`, fetch/create/archive/message/approval functions, Query/Mutation hooks, and actionable `MOError.resolution/retryable/nextAction` fields.

- [ ] **Step 1: Write failing API tests**

Mock `global.fetch` and assert method, URL, and JSON for:

- `POST /api/conversations`;
- `GET /api/conversations?limit=20`;
- `GET /api/conversations/:id/messages?limit=50`;
- message submission with `content` and `idempotency_key`;
- approval decision with `decision` and `idempotency_key`.

Add an error fixture with:

```json
{
  "error": "TURN_ALREADY_RUNNING",
  "detail": "The conversation action conflicts with persisted state",
  "resolution": "Wait for the active turn or resolve its user action",
  "retryable": false,
  "next_action": "reload_conversation"
}
```

Assert the thrown `MOError` retains all five safe fields.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/api/conversations.test.ts src/lib/idempotencyKey.test.ts`

Expected: FAIL because functions do not exist.

- [ ] **Step 3: Implement the helper and API**

```ts
export function createIdempotencyKey(scope: string): string {
  return `${scope}:${crypto.randomUUID()}`
}
```

`conversations.ts` exports resource-scoped keys and hooks. A successful mutation invalidates only its conversation list/detail/messages. Archive removes detail/messages only after a 204 response. Approval invalidates detail/messages and leaves SSE to report continuation.

Extend `MOError` without breaking existing callers:

```ts
export interface MOErrorBody {
  error?: string
  detail?: unknown
  resolution?: string
  retryable?: boolean
  next_action?: string
}

export class MOError extends Error {
  // existing status, errorCode, and detail fields remain
  readonly resolution?: string
  readonly retryable?: boolean
  readonly nextAction?: string
}
```

`toMOError` copies only these declared fields; it never exposes an arbitrary response object.

- [ ] **Step 4: Verify API behavior**

Run: `npm.cmd exec vitest run src/api/conversations.test.ts src/api/client.test.ts src/lib/idempotencyKey.test.ts`

Expected: PASS with encoded IDs and exact request bodies.

- [ ] **Step 5: Commit**

```powershell
git add apps/web/src/lib/idempotencyKey.ts apps/web/src/lib/idempotencyKey.test.ts apps/web/src/api/conversations.ts apps/web/src/api/conversations.test.ts apps/web/src/api/client.ts apps/web/src/api/client.test.ts
git commit -m "feat(web): add Agent conversation API client"
```

---

### Task 3: Implement the resumable conversation stream controller

**Files:**
- Create: `apps/web/src/api/conversationEvents.ts`
- Create: `apps/web/src/features/agent/stream/conversationStreamReducer.ts`
- Create: `apps/web/src/features/agent/stream/useConversationStream.ts`
- Test: `apps/web/src/features/agent/stream/conversationStreamReducer.test.ts`
- Test: `apps/web/src/api/conversationEvents.test.ts`

**Interfaces:**
- Produces: `subscribeConversationEvents(conversationId, since, callbacks)`, `ConversationStreamState`, reducer actions, and `useConversationStream`.

- [ ] **Step 1: Write failing reducer tests**

Assert monotonic `lastSeq`, ignored duplicate events, accumulated `assistant.delta`, replacement on `assistant.completed`, tool status projection, `waiting_user`, and reconnecting state that does not mark failure.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/features/agent/stream/conversationStreamReducer.test.ts`

Expected: FAIL.

- [ ] **Step 3: Implement the pure reducer**

```ts
export interface ConversationStreamState {
  lastSeq: number
  draftByTurn: Record<string, string>
  toolEvents: Record<string, ConversationEvent>
  approvalEvents: Record<string, ConversationEvent>
  connection: 'idle' | 'connecting' | 'open' | 'reconnecting' | 'closed'
}
```

Any event whose `seq <= lastSeq` is ignored. `assistant.completed` clears the matching draft only after the hook requests persisted-message reconciliation.

- [ ] **Step 4: Implement EventSource subscription**

Build `${getApiBaseUrl()}/api/conversations/${encodeURIComponent(id)}/events?since=${since}`. Parse named SSE events as `ConversationEvent`; expose `close()`. Reconnection uses bounded exponential delays and always resumes from the reducer's last confirmed sequence.

- [ ] **Step 5: Implement the hook**

The hook starts only for a real conversation ID, closes on unmount/ID change, calls `queryClient.invalidateQueries` for messages on completion, and never submits a message during reconnect.

- [ ] **Step 6: Verify stream behavior**

Run: `npm.cmd exec vitest run src/features/agent/stream src/api/conversationEvents.test.ts`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add apps/web/src/api/conversationEvents.ts apps/web/src/features/agent/stream
git commit -m "feat(web): add resumable Agent event stream"
```

---

### Task 4: Build conversation navigation and composer

**Files:**
- Create: `apps/web/src/stores/agentUiStore.ts`
- Test: `apps/web/src/stores/agentUiStore.test.ts`
- Create: `apps/web/src/features/agent/components/ConversationSidebar.tsx`
- Create: `apps/web/src/features/agent/components/AgentComposer.tsx`
- Test: `apps/web/src/features/agent/components/AgentComposer.test.tsx`
- Modify: `apps/web/src/app/layouts/AgentLayout.tsx`

**Interfaces:**
- Produces: draft-by-conversation UI store, collapsible/paginated sidebar, idempotent composer, and responsive Agent frame.

- [ ] **Step 1: Write failing store and composer tests**

Assert drafts are isolated by conversation/new route, archived conversations cannot be selected, composer sends one mutation with one generated idempotency key, and active turns disable submission.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/stores/agentUiStore.test.ts src/features/agent/components/AgentComposer.test.tsx`

Expected: FAIL.

- [ ] **Step 3: Implement the UI-only store**

```ts
interface AgentUiState {
  drafts: Record<string, string>
  sidebarOpen: boolean
  contextDrawer: null | { kind: 'task' | 'artifact' | 'evidence' | 'tool'; id: string }
  setDraft(key: string, value: string): void
  clearDraft(key: string): void
  setSidebarOpen(open: boolean): void
  openContext(value: NonNullable<AgentUiState['contextDrawer']>): void
  closeContext(): void
}
```

No conversation/message/tool server object is stored.

- [ ] **Step 4: Implement sidebar and composer**

Sidebar uses conversation queries and `routePaths.agent.*`; archive requires Dialog confirmation. Composer uses a textarea, keyboard-safe submit, active-turn guard, and `createIdempotencyKey('message')`. On accepted response it clears the draft and navigates from `/agent/new` to the returned conversation route when necessary.

- [ ] **Step 5: Verify components**

Run: `npm.cmd exec vitest run src/stores/agentUiStore.test.ts src/features/agent/components/AgentComposer.test.tsx`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add apps/web/src/stores/agentUiStore.ts apps/web/src/features/agent/components apps/web/src/app/layouts/AgentLayout.tsx
git commit -m "feat(web): add Agent navigation and composer"
```

---

### Task 5: Build messages, tool cards, and approval cards

**Files:**
- Create: `apps/web/src/features/agent/components/MessageTimeline.tsx`
- Create: `apps/web/src/features/agent/components/AssistantStream.tsx`
- Create: `apps/web/src/features/agent/components/ToolCallCard.tsx`
- Create: `apps/web/src/features/agent/components/ApprovalCard.tsx`
- Create: `apps/web/src/features/agent/components/AgentErrorCard.tsx`
- Create: `apps/web/src/features/agent/toolPresentation.ts`
- Test: `apps/web/src/features/agent/toolPresentation.test.ts`
- Test: `apps/web/src/features/agent/components/ApprovalCard.test.tsx`

**Interfaces:**
- Produces: sanitized business presentation for tools/errors, server-sequenced timeline, evidence/task links, and approval decisions.

- [ ] **Step 1: Write failing presentation tests**

Assert `toolPresentation` maps known tool groups to Chinese business labels, filters keys matching `key|token|secret|path|base_url`, and uses stable fallback copy for unknown tool names without exposing arguments.

- [ ] **Step 2: Write failing approval tests**

Render risk/reason/impact/required action. Assert approve/reject each send one unique decision key, disable while pending, and never render a completed state before the server response/event.

- [ ] **Step 3: Verify failure**

Run: `npm.cmd exec vitest run src/features/agent/toolPresentation.test.ts src/features/agent/components/ApprovalCard.test.tsx`

Expected: FAIL.

- [ ] **Step 4: Implement the presentation layer**

Tool cards show label, status, summary, `routePaths.tasks.detail(task_id)`, evidence action, next action, and collapsed technical metadata. Error cards show `code/message/resolution/retryable`; no stack or raw payload.

- [ ] **Step 5: Implement timeline ordering**

Sort persisted messages by numeric `seq`, append stream drafts after the last persisted message for their turn, and use `SafeMarkdown` for assistant content. Tool/system messages render structured cards rather than untrusted raw HTML.

- [ ] **Step 6: Verify cards and timeline**

Run: `npm.cmd exec vitest run src/features/agent`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add apps/web/src/features/agent
git commit -m "feat(web): render Agent tools and approvals"
```

---

### Task 6: Implement Agent routes and context drawer

**Files:**
- Create: `apps/web/src/features/agent/AgentNewView.tsx`
- Create: `apps/web/src/features/agent/AgentConversationView.tsx`
- Create: `apps/web/src/features/agent/components/AgentContextDrawer.tsx`
- Create: `apps/web/src/app/routes/AgentNewRoute.tsx`
- Create: `apps/web/src/app/routes/AgentConversationRoute.tsx`
- Test: `apps/web/src/features/agent/AgentConversationView.test.tsx`
- Modify: `apps/web/src/app/router.tsx`

**Interfaces:**
- Consumes: M16-A router/layouts, conversation API/stream, existing task/evidence APIs.
- Produces: complete new, loading, empty, streaming, waiting-user, failed, archived, and restored conversation states.

- [ ] **Step 1: Write the failing route integration test**

Mock conversation/messages/events. Assert persisted history renders, a delta appears only once, waiting approval is actionable, completion triggers refetch, canonical task links use `routePaths`, and archived state disables the composer.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/features/agent/AgentConversationView.test.tsx`

Expected: FAIL.

- [ ] **Step 3: Implement the feature views**

`AgentNewView` renders entry copy, suggested research prompts, and composer. `AgentConversationView` composes timeline, stream, composer, reconnect status, and approval cards. It must not render the Task workflow graph.

- [ ] **Step 4: Implement the context drawer**

Task context uses `useTask`; evidence uses existing evidence query and selects by ID; artifact context remains a safe link/empty state until M16-C provides artifact hooks. Drawer failures stay local to the drawer.

- [ ] **Step 5: Replace planned routes**

Mount the thin Agent route components in `app/router.tsx`. Route components validate params and delegate to feature views.

- [ ] **Step 6: Verify integration and accessibility**

Run:

```powershell
npm.cmd exec vitest run src/features/agent
npm.cmd exec tsc -b --pretty false
```

Expected: PASS; composer, sidebar, drawer, and approval controls have accessible labels and focus behavior.

- [ ] **Step 7: Commit**

```powershell
git add apps/web/src/features/agent apps/web/src/app/routes/AgentNewRoute.tsx apps/web/src/app/routes/AgentConversationRoute.tsx apps/web/src/app/router.tsx
git commit -m "feat(web): deliver M16 Agent workspace"
```

---

### Task 7: Verify and document the M16-B checkpoint

**Files:**
- Modify: `docs/context/MO_Frontend.md`
- Modify: `docs/context/MO_DevPlan.md`

- [ ] **Step 1: Run complete frontend verification**

```powershell
cd apps/web
npm.cmd run test
npm.cmd run lint
npm.cmd run build
```

Expected: PASS.

- [ ] **Step 2: Run static safety checks**

Run: `rg -n "dangerouslySetInnerHTML|api_key|token|base_url|Repository|Adapter|/api/tools" src/features/agent src/api/conversations.ts`

Expected: no raw HTML, secret display, repository/adapter coupling, or unrestricted generic tool endpoint.

- [ ] **Step 3: Update context with evidence**

Record exact test counts and mark M16-B Agent UI complete. Do not mark Artifacts/Report V3 or Welcome complete.

- [ ] **Step 4: Commit**

```powershell
git add docs/context/MO_Frontend.md docs/context/MO_DevPlan.md
git commit -m "docs: record M16-B Agent workspace"
```

## M16-B Completion Gate

- `/agent/new` creates a conversation and `/agent/:conversationId` restores it.
- Streaming resumes by sequence and never duplicates messages or calls.
- Tool and approval cards are typed, auditable, safe, and non-optimistic.
- Agent-created tasks link to canonical Task routes and retain PlanMode/approval boundaries.
- Mobile drawers do not compress or overflow the message timeline.
