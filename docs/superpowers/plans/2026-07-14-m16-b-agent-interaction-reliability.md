# M16-B Agent Interaction Reliability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make first-use Agent conversations responsive and understandable, replace the oversized chat/error presentation, and make production model failures safely diagnosable.

**Architecture:** Preserve the existing two-request conversation API. Use a short-lived Zustand handoff to bridge immediate navigation with durable API/SSE reconciliation, and add safe ModelGateway failure categories without persisting provider details. The user has required serial execution, so this plan is executed inline with no subagents or parallel commands.

**Tech Stack:** React 19, TypeScript 6, React Router 7, TanStack Query 5, Zustand 5, FastAPI, Pydantic, SQLModel, LiteLLM, Vitest, Testing Library, pytest.

## Global Constraints

- Backend conversation, message, turn, approval, and event state remains the only durable truth source.
- Zustand stores only draft, handoff, selection, drawer, and motion-safe UI state.
- No optimistic assistant completion, tool completion, approval, or task state.
- No raw provider body, key, base URL, stack, local path, or tool payload is returned or rendered.
- Existing create conversation and submit message endpoints remain unchanged.
- A real model call requires separate explicit R-004 approval; default tests remain offline.
- Commands run serially; do not dispatch subagents or parallel shell commands.

---

### Task 1: Stabilize API URL and timeout behavior

**Files:**
- Modify: `apps/web/src/api/client.ts`
- Modify: `apps/web/src/api/client.test.ts`
- Modify: `apps/web/src/api/conversations.test.ts`
- Modify: `apps/web/src/api/conversationEvents.test.ts`

**Interfaces:**
- Produces: `buildApiUrl(path: string): string` and bounded `api()` transport errors.
- Consumes: `VITE_API_BASE_URL` and caller-provided `RequestInit.signal`.

- [ ] **Step 1: Write failing URL and timeout tests**

Add tests that compare `new URL(actual, window.location.origin).pathname + search`
instead of assuming a relative URL. Add a client test using fake timers and a
never-resolving fetch:

```ts
it('fails a hanging request with a safe retryable timeout error', async () => {
  vi.useFakeTimers()
  vi.mocked(fetch).mockImplementation((_url, init) =>
    new Promise((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
    }),
  )
  const request = api('/api/conversations', undefined, undefined, 25)
  await vi.advanceTimersByTimeAsync(25)
  await expect(request).rejects.toMatchObject({
    errorCode: 'transport_timeout',
    retryable: true,
  })
})
```

- [ ] **Step 2: Run the failing tests**

Run:

```powershell
cd apps/web
npm.cmd exec -- vitest run src/api/client.test.ts src/api/conversations.test.ts src/api/conversationEvents.test.ts
```

Expected: current configured-base assertions fail and the timeout test fails because `api` has no timeout argument.

- [ ] **Step 3: Implement URL building and bounded requests**

Implement a single builder and a 10-second default timeout while preserving an
external abort signal:

```ts
export const DEFAULT_API_TIMEOUT_MS = 10_000

export function buildApiUrl(path: string): string {
  return `${BASE ?? ''}${path}`
}

export async function api<T>(
  path: string,
  init?: RequestInit,
  expectedStatus?: number,
  timeoutMs = DEFAULT_API_TIMEOUT_MS,
): Promise<T> {
  const timeoutController = new AbortController()
  const timeoutId = window.setTimeout(() => timeoutController.abort('timeout'), timeoutMs)
  const abortFromCaller = () => timeoutController.abort(init?.signal?.reason)
  init?.signal?.addEventListener('abort', abortFromCaller, { once: true })
  try {
    const response = await fetch(buildApiUrl(path), { ...init, signal: timeoutController.signal })
    // Preserve existing typed HTTP parsing.
    return await parseResponse<T>(response, expectedStatus)
  } catch (error) {
    if (timeoutController.signal.aborted && !init?.signal?.aborted) {
      throw new MOError(0, 'transport_timeout', 'Agent service timed out', {
        resolution: 'Retry the connection after confirming the service is running',
        retryable: true,
      })
    }
    throw error
  } finally {
    window.clearTimeout(timeoutId)
    init?.signal?.removeEventListener('abort', abortFromCaller)
  }
}
```

Keep response parsing in a private helper so timeout handling does not duplicate
the existing status and JSON rules.

- [ ] **Step 4: Run focused tests**

Run the Step 2 command. Expected: all selected tests pass with either configured or relative API base.

---

### Task 2: Replace fake conversation rows with explicit connection state

**Files:**
- Modify: `apps/web/src/features/agent/components/ConversationSidebar.tsx`
- Modify: `apps/web/src/features/agent/components/ConversationSidebar.test.tsx`
- Modify: `apps/web/src/index.css`

**Interfaces:**
- Consumes: `useConversations`, `getAgentConnectionPresentation`.
- Produces: `ConversationIndexLoading`, a single accessible loading plate with no row IDs.

- [ ] **Step 1: Write failing sidebar state tests**

Assert loading has one status and no fake rows:

```tsx
expect(screen.getByRole('status', { name: '正在连接会话服务' })).toBeInTheDocument()
expect(screen.queryByTestId('conversation-skeleton')).not.toBeInTheDocument()
expect(screen.queryByText('C-01')).not.toBeInTheDocument()
```

Keep existing empty, error, retry, pagination, active-row, and archive assertions.

- [ ] **Step 2: Verify RED**

Run:

```powershell
cd apps/web
npm.cmd exec -- vitest run src/features/agent/components/ConversationSidebar.test.tsx
```

Expected: FAIL because four `conversation-skeleton` rows are rendered.

- [ ] **Step 3: Implement the loading plate**

Replace `ConversationSkeleton` with:

```tsx
function ConversationIndexLoading() {
  return (
    <div role="status" aria-label="正在连接会话服务" className="mo-conversation-loading">
      <span className="mo-conversation-loading-line" aria-hidden="true" />
      <strong>正在连接会话服务</strong>
      <p>读取已保存的研究会话…</p>
    </div>
  )
}
```

Use one stable-height plate. Reduced-motion CSS must stop the line animation.

- [ ] **Step 4: Verify GREEN**

Run the Step 2 command. Expected: sidebar tests pass.

---

### Task 3: Add a serializable first-message handoff state

**Files:**
- Modify: `apps/web/src/stores/agentUiStore.ts`
- Modify: `apps/web/src/stores/agentUiStore.test.ts`

**Interfaces:**
- Produces:

```ts
export type AgentMessageHandoff = {
  conversationId: string
  content: string
  idempotencyKey: string
  status: 'submitting' | 'accepted' | 'failed'
}
```

- Produces store actions `beginHandoff`, `acceptHandoff`, `failHandoff`, and `clearHandoff`.

- [ ] **Step 1: Write failing store tests**

Cover creation, exact-conversation updates, and clear isolation:

```ts
store.beginHandoff({ conversationId: 'c1', content: 'Question', idempotencyKey: 'k1', status: 'submitting' })
store.acceptHandoff('c1')
expect(useAgentUiStore.getState().handoffs.c1.status).toBe('accepted')
store.clearHandoff('c1')
expect(useAgentUiStore.getState().handoffs.c1).toBeUndefined()
```

- [ ] **Step 2: Verify RED**

Run:

```powershell
cd apps/web
npm.cmd exec -- vitest run src/stores/agentUiStore.test.ts
```

Expected: FAIL because handoff state/actions do not exist.

- [ ] **Step 3: Implement immutable keyed handoffs**

Add `handoffs: Record<string, AgentMessageHandoff>` and actions that ignore IDs
not present for accept/fail/clear. Do not persist the store to localStorage.

- [ ] **Step 4: Verify GREEN**

Run the Step 2 command. Expected: store tests pass.

---

### Task 4: Navigate immediately and reconcile message submission

**Files:**
- Modify: `apps/web/src/features/agent/components/AgentComposer.tsx`
- Modify: `apps/web/src/features/agent/components/AgentComposer.test.tsx`
- Modify: `apps/web/src/features/agent/AgentConversationView.tsx`
- Modify: `apps/web/src/features/agent/AgentConversationView.test.tsx`
- Modify: `apps/web/src/features/agent/components/MessageTimeline.tsx`
- Modify: `apps/web/src/features/agent/components/MessageTimeline.test.tsx`

**Interfaces:**
- Consumes: Task 3 handoff actions and existing idempotent message mutation.
- Produces: immediate route transition after `createConversation` and `pendingHandoff` timeline input.

- [ ] **Step 1: Write failing immediate-navigation test**

Use a deferred message promise. Resolve conversation creation only, then assert
the route changes before message acceptance:

```ts
createMutateAsync.mockResolvedValue({ id: 'conversation-1' })
submitMutateAsync.mockReturnValue(new Promise(() => undefined))
await user.click(screen.getByRole('button', { name: '发送消息' }))
await waitFor(() => expect(locationProbe()).toHaveTextContent('/agent/conversation-1'))
expect(useAgentUiStore.getState().handoffs['conversation-1']).toMatchObject({
  content: 'New question', status: 'submitting',
})
```

- [ ] **Step 2: Write failing reconciliation tests**

Assert the conversation view displays the optimistic content and processing
status, clears it once the persisted user message with equal normalized content
arrives, and preserves a failed handoff with a retry action.

- [ ] **Step 3: Verify RED**

Run:

```powershell
cd apps/web
npm.cmd exec -- vitest run src/features/agent/components/AgentComposer.test.tsx src/features/agent/AgentConversationView.test.tsx src/features/agent/components/MessageTimeline.test.tsx
```

Expected: immediate navigation/handoff tests fail.

- [ ] **Step 4: Implement the handoff sequence**

For `/agent/new`, create the conversation, write the keyed handoff, navigate with
`replace: true`, then submit using the same key. Mark accepted or failed through
the store even after the composer unmounts. Existing-conversation submissions
continue to use local disabled/error state.

Pass the keyed handoff to `MessageTimeline`. Render it only when no persisted
user message matches its idempotent operation outcome. Clear accepted handoffs
from an effect after persistent reconciliation; never clear failed handoffs
automatically.

- [ ] **Step 5: Implement retry without duplicate identities**

The failed handoff action calls the existing mutation with the same content and
idempotency key. Disable it while submitting. A server-accepted model failure is
not a handoff failure and instead offers “编辑后再次发送” by restoring the latest
user content into the conversation draft with a new key on the next submit.

- [ ] **Step 6: Verify GREEN**

Run the Step 3 command. Expected: all selected tests pass.

---

### Task 5: Redesign the conversation reading surface

**Files:**
- Modify: `apps/web/src/features/agent/components/MessageTimeline.tsx`
- Modify: `apps/web/src/features/agent/components/AssistantStream.tsx`
- Modify: `apps/web/src/features/agent/components/AgentErrorCard.tsx`
- Modify: `apps/web/src/features/agent/AgentConversationView.tsx`
- Modify: `apps/web/src/features/agent/components/MessageTimeline.test.tsx`
- Modify: `apps/web/src/features/agent/components/AgentErrorCard.test.tsx`
- Modify: `apps/web/src/index.css`

**Interfaces:**
- Produces: centered `.mo-agent-thread`, compact `.mo-agent-message-user`, editorial `.mo-agent-message-assistant`, inline `.mo-agent-turn-error`, and visible processing state.
- Consumes: server lifecycle, safe failure presentation, latest user content.

- [ ] **Step 1: Write failing semantic/presentation tests**

Assert:

```tsx
expect(thread).toHaveClass('mo-agent-thread')
expect(userMessage).toHaveClass('mo-agent-message-user')
expect(assistantMessage).toHaveClass('mo-agent-message-assistant')
expect(screen.getByRole('status', { name: 'Agent 正在处理请求' })).toBeInTheDocument()
expect(screen.getByRole('button', { name: '编辑后再次发送' })).toBeInTheDocument()
```

Do not assert pixel values in component tests; browser QA owns visual geometry.

- [ ] **Step 2: Verify RED**

Run:

```powershell
cd apps/web
npm.cmd exec -- vitest run src/features/agent/components/MessageTimeline.test.tsx src/features/agent/components/AgentErrorCard.test.tsx src/features/agent/AgentConversationView.test.tsx
```

Expected: new classes, processing state, and recovery action are missing.

- [ ] **Step 3: Implement the reading column**

Use a `max-width: 52rem` centered ordered list. User messages use a pale blue
background, cobalt border marker, and maximum width `min(38rem, 88%)`.
Assistant messages use no enclosing card shadow and rely on typography/spacing.
Keep tool/approval cards unchanged except for alignment inside the reading column.

- [ ] **Step 4: Implement compact failure recovery**

Change `AgentErrorCard` to accept optional `onRecover` and `recoverLabel`. Render
the safe code as secondary metadata, not the headline. The button must call only
the supplied recovery callback; it must not auto-resume a server turn.

- [ ] **Step 5: Implement active processing feedback**

When a turn is accepted/responding and no assistant draft exists, render a
compact line with three decorative dots plus the accessible label “Agent 正在处理请求”.
Reduced motion freezes the dots.

- [ ] **Step 6: Verify GREEN and responsive source rules**

Run the Step 2 command, then:

```powershell
npm.cmd exec -- tsc -b --pretty false
```

Expected: selected tests and typecheck pass.

---

### Task 6: Add safe ModelGateway failure categories

**Files:**
- Modify: `apps/api/mo_api/adapters/model_gateway/gateway.py`
- Modify: `apps/api/mo_api/agents/runtime.py`
- Modify: `apps/api/mo_api/services/agent_failure_presentation.py`
- Modify: `apps/api/mo_api/tests/unit/test_model_gateway.py`
- Modify: `apps/api/mo_api/tests/unit/test_agent_runtime.py`
- Modify: `apps/api/mo_api/tests/unit/test_conversation_service.py`

**Interfaces:**
- Produces: `ModelCallError(code: str, message: str)` with a safe code property.
- Consumes: LiteLLM exception classes without persisting exception text.

- [ ] **Step 1: Write failing classification tests**

Parameterize AuthenticationError, BadRequestError, NotFoundError, Timeout, and a
generic upstream exception. Assert only safe codes survive:

```py
with pytest.raises(ModelCallError) as caught:
    await gateway.complete(profile, messages, retry_ambiguous=False)
assert caught.value.code == "MODEL_AUTH_FAILED"
assert "secret" not in str(caught.value)
```

- [ ] **Step 2: Write failing runtime/read-model tests**

Raise `ModelCallError("MODEL_TIMEOUT", "model request timed out")` from the fake
model. Assert the turn stores `MODEL_TIMEOUT`, and the conversation failure
projection contains only the approved message/resolution/retryable fields.

- [ ] **Step 3: Verify RED**

Run:

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_model_gateway.py apps/api/mo_api/tests/unit/test_agent_runtime.py apps/api/mo_api/tests/unit/test_conversation_service.py -q
```

Expected: safe code assertions fail because all failures collapse to `MODEL_CALL_FAILED`.

- [ ] **Step 4: Implement `ModelCallError.code` and classifier**

Use a private classifier that maps exception types, never exception strings:

```py
class ModelCallError(Exception):
    def __init__(self, code: str = "MODEL_CALL_FAILED", message: str = "model request failed"):
        super().__init__(message)
        self.code = code
```

Map auth, invalid request, not found, timeout, rate limit/service unavailable,
and response normalization failures. Log only `code`, attempt number, and profile
ID. Preserve retry policy: permanent errors do not retry; transient errors follow
the existing bounded policy unless `retry_ambiguous=False`.

- [ ] **Step 5: Persist and present the safe code**

Catch `ModelCallError as exc` in `AgentTurnRuntime` and call
`_fail(turn_id, exc.code)`. Add user-safe presentation entries for each code.

- [ ] **Step 6: Verify GREEN**

Run the Step 3 command. Expected: all focused backend tests pass.

---

### Task 7: Cover production skill selection without bypassing it

**Files:**
- Modify: `apps/api/mo_api/agents/model_protocol.py`
- Modify: `apps/api/mo_api/tests/unit/test_agent_model_protocol.py`
- Modify: `apps/api/mo_api/tests/integration/test_agent_live_model.py`

**Interfaces:**
- Consumes: `GatewayAgentModelClient.select_skill`, five production skill definitions, ModelGateway JSON completion.
- Produces: deterministic unit coverage for selection request/response and an opt-in live lane that executes production selection.

- [ ] **Step 1: Write failing selection contract tests**

Capture gateway calls and assert selection requests JSON mode, validates the
returned skill/version against the catalog, and maps invalid JSON to
`MODEL_RESPONSE_INVALID`.

- [ ] **Step 2: Verify RED**

Run:

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_model_protocol.py -q
```

Expected: invalid-response safe-code assertion fails under the old generic error.

- [ ] **Step 3: Implement validated skill selection**

Keep provider/profile names out of the Agent layer. Validate `skill_id` and
`skill_version` against the passed list before returning; raise
`ModelCallError("MODEL_RESPONSE_INVALID", "model returned invalid skill selection")`
for malformed or unknown selections.

- [ ] **Step 4: Remove the live-lane bypass structurally**

Delete the `_LiveModel.select_skill` override from the live integration test.
Constrain the synthetic prompt and assertions so production selection chooses an
allowed production skill, performs no unapproved external tool side effect, and
uses at most the documented bounded number of calls. Keep the marker/env skip.

- [ ] **Step 5: Verify offline tests**

Run:

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_agent_model_protocol.py apps/api/mo_api/tests/unit/test_agent_runtime.py apps/api/mo_api/tests/integration/test_agent_live_model.py -q
```

Expected: offline tests pass and the live test is skipped without its explicit env switch.

---

### Task 8: Full verification, browser QA, and context update

**Files:**
- Modify: `docs/context/MO_Frontend.md`
- Modify: `docs/context/MO_Backend.md`
- Modify: `docs/context/MO_Backend_Testing.md`
- Modify: `docs/context/MO_DevPlan.md`

**Interfaces:**
- Consumes: Tasks 1 through 7.
- Produces: fresh verification evidence and an honest M16-B reliability checkpoint without marking M16-C/D complete.

- [ ] **Step 1: Run full frontend gates serially**

```powershell
cd apps/web
npm.cmd run test
npm.cmd exec -- tsc -b --pretty false
npm.cmd run lint
npm.cmd run build
```

Expected: every command exits 0; record exact test/module counts.

- [ ] **Step 2: Run backend gates serially**

```powershell
cd D:\MyProject\MO
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_model_gateway.py apps/api/mo_api/tests/unit/test_agent_model_protocol.py apps/api/mo_api/tests/unit/test_agent_runtime.py apps/api/mo_api/tests/unit/test_conversation_service.py apps/api/mo_api/tests/integration/test_conversations_api.py apps/api/mo_api/tests/integration/test_conversation_sse.py -q
apps\api\.venv\Scripts\python.exe -m pytest -q
```

Expected: focused and default offline suites pass; live markers remain skipped.

- [ ] **Step 3: Start local servers without installing dependencies**

Use existing environments. Start FastAPI and Vite on free local ports, record
their URLs, and do not expose configured API/model values in UI or logs.

- [ ] **Step 4: Perform browser QA**

Verify desktop, narrow mobile, and reduced motion:

- empty sidebar shows no fake conversations and resolves loading;
- first send navigates immediately and shows optimistic question + processing;
- persisted message replaces the handoff exactly once;
- model/runtime failure is compact, safe, and recoverable;
- successful assistant Markdown uses the centered reading surface;
- no overlap, horizontal overflow, hidden focus ring, or perpetual animation.

- [ ] **Step 5: Update context with exact evidence**

Document the repaired behavior, safe error codes, coverage gap closure, commands,
counts, and the fact that no paid live probe ran without approval. Keep M16-C/D pending.

- [ ] **Step 6: Request explicit live-probe approval if still needed**

Only after all offline/browser gates pass, ask for one bounded production
`select_skill` probe. If approval is absent, report the unverified live-provider
residual without claiming the live path succeeds.

## Completion Gate

- Empty history never looks like persisted conversations or spins indefinitely.
- New-conversation send navigates immediately and exposes durable progress/recovery.
- Timeline presentation matches the quiet research-workspace design on desktop/mobile.
- HTTP/SSE/backend/runtime failures are distinguished without leaking secrets.
- Production skill selection is covered offline and no longer bypassed by the live test structure.
- Full frontend and backend offline gates pass.
- Browser QA covers the three reported user workflows.
- Live provider success is claimed only after explicit R-004 approval and a passing probe.
