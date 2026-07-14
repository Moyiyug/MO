# M16-B Dynamic Research Atlas Completion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish M16-B by turning the functional Agent workspace into the approved Dynamic Research Atlas, including an indexed conversation rail, safe connection diagnostics, an expressive new-conversation entry, motion, responsive behavior, and browser-verified visual quality.

**Architecture:** Keep conversation data and mutations in the existing TanStack Query hooks and UI draft/drawer state in Zustand. Add one pure connection-presentation classifier, keep the sidebar and entry view as bounded feature components, and express the visual grammar through semantic markup plus shared CSS classes. No backend schema, WebGL, second state store, or optimistic workflow state is introduced.

**Tech Stack:** React 19, TypeScript 6, Vite 8, TanStack Query 5, Zustand, React Router, Tailwind CSS 4, Vitest, Testing Library, CSS keyframes.

## Global Constraints

- Preserve R-001 through R-004; visual completion cannot advance PlanMode, approval, evidence, conversation, or task state.
- API state remains TanStack Query state; Zustand remains limited to drafts and UI preferences.
- Never display raw response bodies, stack traces, tokens, absolute paths, or the configured API base URL.
- `C-01` sequence labels are presentation-only and never become API identifiers, cache keys, or persisted fields.
- Work surfaces use readable A intensity; expressive B intensity is limited to `/agent/new`, empty/loading states, and short transitions.
- No persistent WebGL runs in Agent or Task workspaces. M16-D retains `/welcome` WebGL ownership.
- All decorative markup is non-interactive and `aria-hidden`; `prefers-reduced-motion` must remain usable.
- No new dependency is required; use the existing CSS and icon stack.

---

### Task 1: Safe Agent connection diagnostics

**Files:**
- Create: `apps/web/src/features/agent/connectionPresentation.ts`
- Create: `apps/web/src/features/agent/connectionPresentation.test.ts`
- Modify: `apps/web/src/api/client.ts`
- Test: `apps/web/src/api/client.test.ts`

**Interfaces:**
- Consumes: `MOError`, `getApiBaseUrl()` from `@/api/client`.
- Produces: `type AgentConnectionPresentation` and `getAgentConnectionPresentation(error: unknown, configured: boolean): AgentConnectionPresentation`; `isApiConfigured(): boolean`.

- [ ] **Step 1: Write failing classifier and client tests**

```ts
expect(getAgentConnectionPresentation(new TypeError('Failed to fetch'), false)).toMatchObject({
  kind: 'configuration',
  title: 'Agent 服务尚未配置',
  canRetry: false,
})
expect(getAgentConnectionPresentation(new TypeError('Failed to fetch'), true)).toMatchObject({
  kind: 'offline',
  title: 'Agent 服务未连接',
  canRetry: true,
})
expect(getAgentConnectionPresentation(new MOError(503, 'service_unavailable', 'unsafe detail', {
  resolution: '稍后重试', retryable: true,
}), true)).toEqual({
  kind: 'api', title: 'Agent 服务暂不可用', description: '稍后重试', canRetry: true,
})
expect(JSON.stringify(presentation)).not.toContain('unsafe detail')
expect(typeof isApiConfigured()).toBe('boolean')
```

- [ ] **Step 2: Run tests and confirm RED**

Run: `cd apps/web; npm.cmd exec -- vitest run src/features/agent/connectionPresentation.test.ts src/api/client.test.ts`

Expected: FAIL because the classifier and `isApiConfigured` do not exist.

- [ ] **Step 3: Implement the minimal safe classifier**

```ts
export type AgentConnectionPresentation = {
  kind: 'configuration' | 'offline' | 'api'
  title: string
  description: string
  canRetry: boolean
}

export function getAgentConnectionPresentation(
  error: unknown,
  configured: boolean,
): AgentConnectionPresentation {
  if (!configured) return {
    kind: 'configuration', title: 'Agent 服务尚未配置',
    description: '请先完成前端 API 配置，再重新打开工作台。', canRetry: false,
  }
  if (error instanceof MOError) return {
    kind: 'api', title: 'Agent 服务暂不可用',
    description: error.resolution || error.nextAction || '服务返回错误，请稍后重试。',
    canRetry: error.retryable !== false,
  }
  return {
    kind: 'offline', title: 'Agent 服务未连接',
    description: '请确认 Agent 服务正在运行，然后重试连接。', canRetry: true,
  }
}
```

Add `export function isApiConfigured(): boolean { return Boolean(BASE) }` without exposing `BASE`.

- [ ] **Step 4: Run focused tests and confirm GREEN**

Run: `cd apps/web; npm.cmd exec -- vitest run src/features/agent/connectionPresentation.test.ts src/api/client.test.ts`

Expected: both files pass and unsafe detail/base URL values are absent from rendered presentation.

- [ ] **Step 5: Commit**

```powershell
git add apps/web/src/api/client.ts apps/web/src/api/client.test.ts apps/web/src/features/agent/connectionPresentation.ts apps/web/src/features/agent/connectionPresentation.test.ts
git commit -m "feat(web): classify agent connection failures safely"
```

### Task 2: Indexed conversation atlas rail

**Files:**
- Modify: `apps/web/src/features/agent/components/ConversationSidebar.tsx`
- Modify: `apps/web/src/features/agent/components/ConversationSidebar.test.tsx`
- Modify: `apps/web/src/app/layouts/AgentLayout.tsx`
- Modify: `apps/web/src/app/layouts/AgentLayout.responsive.test.tsx`
- Modify: `apps/web/src/index.css`

**Interfaces:**
- Consumes: `getAgentConnectionPresentation`, `isApiConfigured`, existing `useConversations`, `useArchiveConversation`, `routePaths`, and the active `conversationId` route parameter.
- Produces: semantic conversation index rows with `C-01` labels, active route state, safe diagnostics, server cursor pagination, and reusable `.mo-conversation-*` CSS classes.

- [ ] **Step 1: Extend sidebar tests for the atlas behavior**

```tsx
render(<MemoryRouter initialEntries={['/agent/live%20%2F1']}><Routes>
  <Route path="/agent/:conversationId" element={<ConversationSidebar />} />
</Routes></MemoryRouter>)
expect(screen.getByText('C-01')).toBeInTheDocument()
expect(screen.getByRole('link', { name: /Active research/ })).toHaveAttribute('aria-current', 'page')
expect(screen.getByText('3 messages')).toBeInTheDocument()
```

Add separate loading-skeleton and error-diagnostic cases. The configured TypeError case must render “Agent 服务未连接” and Retry; the unconfigured case must render “Agent 服务尚未配置” without Retry. Preserve existing archive and cursor tests.

- [ ] **Step 2: Run sidebar/layout tests and confirm RED**

Run: `cd apps/web; npm.cmd exec -- vitest run src/features/agent/components/ConversationSidebar.test.tsx src/app/layouts/AgentLayout.responsive.test.tsx`

Expected: FAIL because sequence labels, active state, metadata, skeleton, and diagnostic plate are absent.

- [ ] **Step 3: Implement semantic rows and diagnostics**

Pass `displayIndex` and `activeConversationId` into each row. Use `decodeURIComponent`-safe route params from `useParams`, add `aria-current="page"` only to the active link, render `last_message_seq` as activity metadata, and keep archived rows disabled. Replace the generic error block with the pure presentation classifier. Keep retry tied to `refetch()` only when `canRetry` is true.

Use CSS classes instead of large inline utility strings:

```tsx
<span className="mo-conversation-index" aria-hidden="true">
  C-{String(displayIndex + 1).padStart(2, '0')}
</span>
<Link className="mo-conversation-link" aria-current={active ? 'page' : undefined}>…</Link>
```

The sidebar shell gains a vertical cobalt coordinate spine; active rows use cobalt fill/white text; loading rows draw once from line skeleton to partial fill. Increase the desktop rail to `20rem` only if the message column remains `minmax(0,1fr)` and responsive tests prove no overflow.

- [ ] **Step 4: Run focused tests and confirm GREEN**

Run: `cd apps/web; npm.cmd exec -- vitest run src/features/agent/components/ConversationSidebar.test.tsx src/app/layouts/AgentLayout.responsive.test.tsx`

Expected: sidebar and responsive tests pass, including archive/pagination behavior.

- [ ] **Step 5: Commit**

```powershell
git add apps/web/src/features/agent/components/ConversationSidebar.tsx apps/web/src/features/agent/components/ConversationSidebar.test.tsx apps/web/src/app/layouts/AgentLayout.tsx apps/web/src/app/layouts/AgentLayout.responsive.test.tsx apps/web/src/index.css
git commit -m "feat(web): redesign conversation list as research atlas"
```

### Task 3: Expressive Agent entry and motion

**Files:**
- Create: `apps/web/src/features/agent/components/AgentAtlasField.tsx`
- Create: `apps/web/src/features/agent/components/AgentAtlasField.test.tsx`
- Modify: `apps/web/src/features/agent/AgentNewView.tsx`
- Modify: `apps/web/src/features/agent/AgentNewView.test.tsx`
- Modify: `apps/web/src/index.css`

**Interfaces:**
- Consumes: existing suggestion prompts, `useAgentUiStore.setDraft`, and `AgentComposer`.
- Produces: `AgentAtlasField`, an `aria-hidden` decorative SVG/CSS layer; numbered `.mo-prompt-slice` buttons; `.mo-agent-entry-*` entrance/focus classes.

- [ ] **Step 1: Write failing structure and accessibility tests**

```tsx
expect(screen.getByText('01 / ROUTE')).toBeInTheDocument()
expect(screen.getByText('02 / TEST')).toBeInTheDocument()
expect(screen.getByText('03 / MAP')).toBeInTheDocument()
expect(screen.getByTestId('agent-atlas-field')).toHaveAttribute('aria-hidden', 'true')
expect(screen.getByRole('heading', { name: /从问题出发/ })).toBeInTheDocument()
```

Keep the existing test proving a suggestion only writes the `new` draft. Assert the outer container keeps `min-w-0`, `min-h-0`, and safe overflow classes.

- [ ] **Step 2: Run entry tests and confirm RED**

Run: `cd apps/web; npm.cmd exec -- vitest run src/features/agent/AgentNewView.test.tsx src/features/agent/components/AgentAtlasField.test.tsx`

Expected: FAIL because the atlas field and numbered slices do not exist.

- [ ] **Step 3: Implement the atlas field and asymmetric entry**

Create a lightweight decorative SVG with grid points, joint rings, connecting paths, and cropped glyph fragments. The SVG is always `aria-hidden`, `focusable="false"`, and `pointer-events: none`. Restructure the hero into an asymmetric headline lockup, three staggered prompt slices, and the existing composer.

Add finite CSS animations:

```css
.mo-atlas-line { stroke-dasharray: 1; stroke-dashoffset: 1; animation: mo-atlas-draw 900ms ease-out forwards; }
.mo-prompt-slice { animation: mo-atlas-resolve 420ms ease-out both; }
.mo-agent-entry:focus-within .mo-atlas-focus-line { transform: scaleX(1); opacity: .72; }
```

Stagger slices with explicit modifier classes. Do not add infinite background motion. Existing reduced-motion rules collapse animation duration.

- [ ] **Step 4: Run focused tests and confirm GREEN**

Run: `cd apps/web; npm.cmd exec -- vitest run src/features/agent/AgentNewView.test.tsx src/features/agent/components/AgentAtlasField.test.tsx src/features/agent/components/AgentComposer.test.tsx`

Expected: entry, atlas, suggestion, and first-conversation composer tests pass.

- [ ] **Step 5: Commit**

```powershell
git add apps/web/src/features/agent/components/AgentAtlasField.tsx apps/web/src/features/agent/components/AgentAtlasField.test.tsx apps/web/src/features/agent/AgentNewView.tsx apps/web/src/features/agent/AgentNewView.test.tsx apps/web/src/index.css
git commit -m "feat(web): add dynamic research atlas agent entry"
```

### Task 4: Full verification, browser QA, and M16-B checkpoint

**Files:**
- Modify: `docs/context/MO_DevPlan.md`
- Modify: `docs/context/MO_Frontend.md`
- Test: all `apps/web` tests

**Interfaces:**
- Consumes: Tasks 1–3 completed UI and the approved design spec.
- Produces: reproducible desktop/mobile screenshots, verified reduced-motion behavior, final M16-B checkpoint evidence, and documentation that does not mark M16-C/D complete.

- [ ] **Step 1: Run the full automated gate**

```powershell
cd apps/web
npm.cmd run test
npm.cmd exec -- tsc -b --pretty false
npm.cmd run lint
npm.cmd run build
```

Expected: all commands exit 0. Record exact test/module counts from fresh output; do not copy historical counts.

- [ ] **Step 2: Run browser QA with a controlled API state**

Start the frontend with the documented API configuration and test:

- `/agent/new` at 1440×900 and 390×844;
- a populated conversation list with an active row;
- empty, loading, service-unreachable, and typed API error presentations;
- archive confirmation and cursor pagination;
- keyboard tab order and mobile conversation drawer;
- reduced motion via `prefers-reduced-motion: reduce`.

Expected: no horizontal overflow; the composer and conversation timeline remain readable; decoration does not capture pointer/focus; service errors do not expose base URL/path/stack/raw response.

- [ ] **Step 3: Capture desktop and mobile screenshots**

Save screenshots under `docs/superpowers/qa/m16-b-agent-atlas-desktop.png` and `docs/superpowers/qa/m16-b-agent-atlas-mobile.png`. Verify they show white/gray fields, cobalt structure lines, indexed rows/slices, asymmetric hierarchy, and a stable readable work surface.

- [ ] **Step 4: Update context with fresh evidence**

In `MO_DevPlan.md`, close only the M16-B visual checkpoint and record exact verification outputs. In `MO_Frontend.md`, describe the delivered classes/components and retained M16-C/M16-D boundary. Do not mark Research Task workspace or `/welcome` complete.

- [ ] **Step 5: Commit the verified checkpoint**

```powershell
git add -f docs/context/MO_DevPlan.md docs/context/MO_Frontend.md docs/superpowers/qa/m16-b-agent-atlas-desktop.png docs/superpowers/qa/m16-b-agent-atlas-mobile.png
git commit -m "docs(m16): close agent atlas visual checkpoint"
```

- [ ] **Step 6: Request code review before publication**

Review the branch diff against F-016, F-017, P-010 and R-001–R-004. Address actionable findings, rerun affected focused tests plus the full gate, then create the requested PR and merge only after checks pass.
