# M16-A Route and Design Foundations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace MO's pathname-driven routing shell with typed object routes, canonical task redirects, independent Agent/Task layouts, and testable visual foundations while keeping all existing task flows usable.

**Architecture:** `createBrowserRouter` becomes the only router; `routePaths` owns URL construction and `getTaskPrimaryRoute` owns TaskStatus routing. GlobalShell, AgentLayout, and TaskLayout consume route metadata and backend state without pathname substring checks.

**Tech Stack:** React 19, TypeScript 6, React Router 7, TanStack Query 5, Zustand 5, Tailwind CSS 4, Vitest, Testing Library, jsdom.

## Global Constraints

- Implements PRD P-001 through P-011 and routing prerequisites for F-016 through F-020.
- Preserve R-001 through R-004; frontend navigation never bypasses PlanMode, approval, or `waiting_user`.
- TanStack Query owns server state; Zustand stores UI-only state.
- API base URL remains `VITE_API_BASE_URL`; no model or secret configuration enters frontend code.
- Existing user worktree changes outside `apps/web` and these plan files are preserved.
- Every task ends with focused tests and a commit; full `npm run test`, `npm run lint`, and `npm run build` close the subproject.
- New test dependencies require explicit R-004 approval before the install command.

---

### Task 1: Add the component-test harness

**Files:**
- Modify: `apps/web/package.json`
- Modify: `apps/web/vite.config.ts`
- Create: `apps/web/src/test/setup.ts`
- Create: `apps/web/src/test/renderWithProviders.tsx`
- Test: `apps/web/src/test/renderWithProviders.test.tsx`

**Interfaces:**
- Produces: `renderWithProviders(ui, options?)`, Vitest `jsdom` environment, DOM cleanup, and QueryClient isolation.

- [ ] **Step 1: Obtain dependency approval**

Record approval for this R-004 action before running the install command. Do not bundle this approval with the later WebGL dependency approval.

- [ ] **Step 2: Install the approved test dependencies**

Run:

```powershell
cd apps/web
npm.cmd install --save-dev vitest jsdom @testing-library/react @testing-library/user-event @testing-library/jest-dom
```

Expected: `package.json` and the existing lockfile include the five development dependencies; no production dependency changes.

- [ ] **Step 3: Write the failing provider test**

```tsx
import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderWithProviders } from './renderWithProviders'

describe('renderWithProviders', () => {
  it('renders children under an isolated query client', () => {
    renderWithProviders(<p>MO test surface</p>)
    expect(screen.getByText('MO test surface')).toBeInTheDocument()
  })
})
```

- [ ] **Step 4: Run the test to verify it fails**

Run: `npm.cmd exec vitest run src/test/renderWithProviders.test.tsx`

Expected: FAIL because `renderWithProviders` and test setup do not exist.

- [ ] **Step 5: Implement the harness and scripts**

Add scripts:

```json
{
  "scripts": {
    "test:contracts": "node --test tests/*.test.mjs",
    "test:unit": "vitest run",
    "test": "npm run test:contracts && npm run test:unit"
  }
}
```

Add Vitest configuration to `vite.config.ts`:

```ts
test: {
  environment: 'jsdom',
  setupFiles: ['./src/test/setup.ts'],
  css: true,
},
```

Create setup:

```ts
import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

afterEach(cleanup)
```

Create the provider helper:

```tsx
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, type RenderOptions } from '@testing-library/react'
import type { ReactElement, ReactNode } from 'react'

export function renderWithProviders(
  ui: ReactElement,
  options?: Omit<RenderOptions, 'wrapper'>,
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  }
  return { queryClient, ...render(ui, { wrapper: Wrapper, ...options }) }
}
```

- [ ] **Step 6: Verify the harness and existing contracts**

Run: `npm.cmd run test`

Expected: existing Node contract tests and the new Vitest test PASS.

- [ ] **Step 7: Commit**

```powershell
git add apps/web/package.json apps/web/package-lock.json apps/web/vite.config.ts apps/web/src/test
git commit -m "test(web): add M16 component test harness"
```

---

### Task 2: Centralize typed route paths

**Files:**
- Create: `apps/web/src/app/routePaths.ts`
- Test: `apps/web/src/app/routePaths.test.ts`
- Modify: `apps/web/tests/m3.test.mjs`
- Modify: `apps/web/tests/report-view.test.mjs`

**Interfaces:**
- Produces: `routePaths`, `legacyRoutePaths`, `TaskSectionKey`, and URL-encoded path parameters.
- Consumers: every navigation component in M16-A through M16-D.

- [ ] **Step 1: Write the failing route-path tests**

```ts
import { describe, expect, it } from 'vitest'
import { routePaths } from './routePaths'

describe('routePaths', () => {
  it('builds canonical Agent and Task URLs', () => {
    expect(routePaths.agent.new()).toBe('/agent/new')
    expect(routePaths.agent.conversation('c/1')).toBe('/agent/c%2F1')
    expect(routePaths.tasks.detail('t 1')).toBe('/tasks/t%201')
    expect(routePaths.tasks.reportSection('t1', 'decision_path')).toBe(
      '/tasks/t1/report/decision_path',
    )
  })
})
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npm.cmd exec vitest run src/app/routePaths.test.ts`

Expected: FAIL because `routePaths.ts` does not exist.

- [ ] **Step 3: Implement the builders**

```ts
const segment = (value: string) => encodeURIComponent(value)

export type TaskSectionKey =
  | 'plan'
  | 'workflow'
  | 'artifacts'
  | 'evidence'
  | 'comparison'
  | 'report'

export const routePaths = {
  root: () => '/',
  welcome: () => '/welcome',
  settings: () => '/settings',
  agent: {
    new: () => '/agent/new',
    conversation: (conversationId: string) => `/agent/${segment(conversationId)}`,
  },
  tasks: {
    list: () => '/tasks',
    new: () => '/tasks/new',
    detail: (taskId: string) => `/tasks/${segment(taskId)}`,
    section: (taskId: string, section: TaskSectionKey) =>
      `/tasks/${segment(taskId)}/${section}`,
    reportSection: (taskId: string, sectionKey: string) =>
      `/tasks/${segment(taskId)}/report/${segment(sectionKey)}`,
  },
} as const

export const legacyRoutePaths = {
  history: '/history',
  reportFull: 'report/full',
  reportData: 'report/data',
  reportEvidence: 'report/evidence',
} as const
```

- [ ] **Step 4: Update source-contract tests**

Replace assertions that require legacy report modes in `App.tsx` with assertions that require `routePaths` and redirect coverage. Keep the SafeMarkdown and evidence assertions unchanged.

- [ ] **Step 5: Run focused tests**

Run: `npm.cmd exec vitest run src/app/routePaths.test.ts`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add apps/web/src/app/routePaths.ts apps/web/src/app/routePaths.test.ts apps/web/tests/m3.test.mjs apps/web/tests/report-view.test.mjs
git commit -m "feat(web): add canonical M16 route paths"
```

---

### Task 3: Add the single TaskStatus-to-route decision

**Files:**
- Create: `apps/web/src/app/taskPrimaryRoute.ts`
- Test: `apps/web/src/app/taskPrimaryRoute.test.ts`
- Create: `apps/web/src/app/routeLoaders.ts`

**Interfaces:**
- Consumes: `TaskResponse`, `fetchTask`, `routePaths`.
- Produces: `getTaskPrimaryRoute(task: TaskResponse): string` and `taskCanonicalLoader({ params }): Promise<Response>`.

- [ ] **Step 1: Write exhaustive failing tests**

```ts
import { describe, expect, it } from 'vitest'
import type { TaskResponse } from '@/types/task'
import { getTaskPrimaryRoute } from './taskPrimaryRoute'

const task = (status: TaskResponse['status']): TaskResponse => ({
  task_id: 't1', goal: 'g', status, repo_urls: [], paper_urls: [],
  output_language: 'zh', template: null,
  permissions: { allow_web_search: false, allow_repo_clone: true,
    allow_smoke_test: false, allow_dependency_install: false,
    has_gpu: false, max_runtime_minutes: 30 },
  created_at: '2026-07-13T00:00:00Z',
})

describe('getTaskPrimaryRoute', () => {
  it.each([
    ['CREATED', '/tasks/t1/plan'],
    ['PLANNING', '/tasks/t1/plan'],
    ['WAITING_USER_CLARIFICATION', '/tasks/t1/plan'],
    ['WAITING_USER_APPROVAL', '/tasks/t1/plan'],
    ['PLAN_APPROVED', '/tasks/t1/workflow'],
    ['EXECUTING', '/tasks/t1/workflow'],
    ['REPLANNING', '/tasks/t1/plan'],
    ['REPORT_DRAFT', '/tasks/t1/report'],
    ['REVIEW_REQUIRED', '/tasks/t1/report'],
    ['DONE', '/tasks/t1/report'],
    ['FAILED', '/tasks/t1/workflow'],
  ] as const)('%s maps to %s', (status, expected) => {
    expect(getTaskPrimaryRoute(task(status))).toBe(expected)
  })
})
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npm.cmd exec vitest run src/app/taskPrimaryRoute.test.ts`

Expected: FAIL because the mapping does not exist.

- [ ] **Step 3: Implement the exhaustive mapping**

```ts
export function getTaskPrimaryRoute(task: TaskResponse): string {
  switch (task.status) {
    case 'CREATED':
    case 'PLANNING':
    case 'WAITING_USER_CLARIFICATION':
    case 'WAITING_USER_APPROVAL':
    case 'REPLANNING':
      return routePaths.tasks.section(task.task_id, 'plan')
    case 'PLAN_APPROVED':
    case 'EXECUTING':
    case 'FAILED':
      return routePaths.tasks.section(task.task_id, 'workflow')
    case 'REPORT_DRAFT':
    case 'REVIEW_REQUIRED':
    case 'DONE':
      return routePaths.tasks.section(task.task_id, 'report')
  }
}
```

Implement `taskCanonicalLoader` by validating `params.taskId`, calling `fetchTask`, and returning `redirect(getTaskPrimaryRoute(task))`. Missing IDs throw a 404 `Response`.

- [ ] **Step 4: Run focused tests and type-check**

Run:

```powershell
npm.cmd exec vitest run src/app/taskPrimaryRoute.test.ts
npm.cmd exec tsc -b --pretty false
```

Expected: PASS with an exhaustive switch and no TypeScript error.

- [ ] **Step 5: Commit**

```powershell
git add apps/web/src/app/taskPrimaryRoute.ts apps/web/src/app/taskPrimaryRoute.test.ts apps/web/src/app/routeLoaders.ts
git commit -m "feat(web): centralize task canonical routing"
```

---

### Task 4: Introduce GlobalShell and route boundaries

**Files:**
- Create: `apps/web/src/app/layouts/GlobalShell.tsx`
- Create: `apps/web/src/app/routes/RouteErrorPage.tsx`
- Create: `apps/web/src/app/routes/RoutePendingPage.tsx`
- Create: `apps/web/src/app/routes/PlannedRoutePage.tsx`
- Test: `apps/web/src/app/layouts/GlobalShell.test.tsx`
- Modify: `apps/web/src/index.css`

**Interfaces:**
- Produces: Global navigation with MO → `/welcome`, Agent, Research Tasks, Settings; `<Outlet />`; safe route recovery UI.

- [ ] **Step 1: Write the failing shell test**

Render `GlobalShell` inside a memory router and assert links for `/welcome`, `/agent/new`, `/tasks`, and `/settings`, plus an outlet child. Assert the shell contains no `useLocation` or pathname preset API.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/app/layouts/GlobalShell.test.tsx`

Expected: FAIL because the shell does not exist.

- [ ] **Step 3: Implement the shell and base visual tokens**

The shell must use `NavLink` and `routePaths`, expose a skip link, and render:

```tsx
<div className="mo-shell">
  <a className="mo-skip-link" href="#main-content">跳到主要内容</a>
  <header className="mo-global-header">
    <NavLink to={routePaths.welcome()}>MO</NavLink>
    <nav aria-label="全局导航">
      <NavLink to={routePaths.agent.new()}>Agent</NavLink>
      <NavLink to={routePaths.tasks.list()}>研究任务</NavLink>
      <NavLink to={routePaths.settings()}>设置</NavLink>
    </nav>
  </header>
  <main id="main-content"><Outlet /></main>
</div>
```

Add semantic tokens for ink, paper, blueprint blue, electric cyan, line, status colors, motion durations, and cut-corner clip paths. Do not change claim/evidence status colors.

- [ ] **Step 4: Implement recovery pages**

`RouteErrorPage` uses `useRouteError`, maps 404/409/generic failures to safe Chinese copy, and links to Agent or Task list. `PlannedRoutePage` explicitly says the surface is being migrated and never claims an unimplemented capability is live.

- [ ] **Step 5: Run focused tests**

Run: `npm.cmd exec vitest run src/app/layouts/GlobalShell.test.tsx`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add apps/web/src/app/layouts/GlobalShell.tsx apps/web/src/app/routes apps/web/src/index.css
git commit -m "feat(web): add M16 global shell and route boundaries"
```

---

### Task 5: Introduce AgentLayout and TaskLayout

**Files:**
- Create: `apps/web/src/app/layouts/AgentLayout.tsx`
- Create: `apps/web/src/app/layouts/TaskLayout.tsx`
- Create: `apps/web/src/features/tasks/components/TaskStageRail.tsx`
- Create: `apps/web/src/features/tasks/taskStageState.ts`
- Test: `apps/web/src/features/tasks/taskStageState.test.ts`
- Test: `apps/web/src/app/layouts/TaskLayout.test.tsx`

**Interfaces:**
- Produces: `TASK_STAGES`, `getTaskStageState(task, availability)`, two-column Agent frame, task stage navigation, and one top status slot.

- [ ] **Step 1: Write failing stage-state tests**

Assert that planning tasks activate Plan, executing tasks activate Workflow, report tasks activate Report, unavailable artifacts are disabled, and `WAITING_USER_APPROVAL` marks Plan as blocked.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/features/tasks/taskStageState.test.ts`

Expected: FAIL because stage state is undefined.

- [ ] **Step 3: Implement the pure stage model**

```ts
export type TaskStageId = 'plan' | 'workflow' | 'artifacts' | 'evidence' | 'comparison' | 'report'
export interface TaskStageAvailability {
  artifacts: boolean; evidence: boolean; comparison: boolean; report: boolean
}
export interface TaskStageView {
  id: TaskStageId; label: string; href: string; active: boolean;
  available: boolean; blocked: boolean
}
export function getTaskStageState(
  task: TaskResponse,
  availability: TaskStageAvailability,
): TaskStageView[]
```

Use `routePaths` for every `href`. Availability never mutates the task.

- [ ] **Step 4: Build the layouts**

`AgentLayout` renders sidebar and outlet slots without task navigation. `TaskLayout` loads `useTask(taskId)`, displays `QueryState`, status badge, primary-action slot, responsive `TaskStageRail`, and `<Outlet />`. Remove `getPagePreset(pathname)` behavior entirely.

- [ ] **Step 5: Verify layout behavior**

Run:

```powershell
npm.cmd exec vitest run src/features/tasks/taskStageState.test.ts src/app/layouts/TaskLayout.test.tsx
npm.cmd exec tsc -b --pretty false
```

Expected: PASS; no pathname substring checks.

- [ ] **Step 6: Commit**

```powershell
git add apps/web/src/app/layouts apps/web/src/features/tasks
git commit -m "feat(web): add Agent and Task workspace layouts"
```

---

### Task 6: Switch to the object router with compatibility redirects

**Files:**
- Create: `apps/web/src/app/router.tsx`
- Create: `apps/web/src/app/routes/LegacyRedirect.tsx`
- Test: `apps/web/src/app/router.test.tsx`
- Modify: `apps/web/src/main.tsx`
- Modify: `apps/web/src/App.tsx`
- Modify: `apps/web/src/pages/HistoryPage.tsx`
- Modify: `apps/web/src/pages/TaskCreatePage.tsx`
- Modify: `apps/web/src/pages/PlanReviewPage.tsx`
- Modify: `apps/web/src/pages/WorkflowPage.tsx`
- Modify: `apps/web/src/pages/ComparisonPage.tsx`
- Modify: `apps/web/src/pages/ReportPage.tsx`

**Interfaces:**
- Produces: exported `router`; all navigation in touched pages consumes `routePaths`.
- Consumes: existing page components as temporary route elements until M16-B/C decomposition.

- [ ] **Step 1: Write failing router tests**

Use `createMemoryRouter` against exported route objects and assert:

- `/` redirects to `/agent/new`;
- `/history` redirects to `/tasks`;
- report/full → report;
- report/data → artifacts;
- Agent and Task errors render independent boundaries.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/app/router.test.tsx`

Expected: FAIL because the object router does not exist.

- [ ] **Step 3: Build the object route tree**

Use lazy route modules for existing pages. Mount temporary `PlannedRoutePage` only for `/welcome`, Agent, Artifacts, Evidence, and Settings until their owning subproject replaces it. Register `taskCanonicalLoader` at `/tasks/:taskId` index and explicit legacy redirects.

- [ ] **Step 4: Switch the root provider**

Replace `BrowserRouter + <App />` with:

```tsx
<QueryClientProvider client={queryClient}>
  <RouterProvider router={router} />
  <Toaster richColors position="top-right" />
</QueryClientProvider>
```

Make `App.tsx` export only reusable `PageFallback` or remove it if no consumer remains.

- [ ] **Step 5: Replace scattered URLs in touched pages**

Replace every internal `/tasks/...` and `/history` string in the six routed pages with `routePaths`. External source URIs remain normal anchors.

- [ ] **Step 6: Run router and contract tests**

Run:

```powershell
npm.cmd exec vitest run src/app/router.test.tsx src/app/routePaths.test.ts src/app/taskPrimaryRoute.test.ts
npm.cmd run test:contracts
```

Expected: PASS; old report-mode contract tests now assert redirects and no pathname dispatch.

- [ ] **Step 7: Commit**

```powershell
git add apps/web/src/app/router.tsx apps/web/src/app/routes/LegacyRedirect.tsx apps/web/src/main.tsx apps/web/src/App.tsx apps/web/src/pages
git commit -m "refactor(web): adopt M16 object routing"
```

---

### Task 7: Verify and document the M16-A checkpoint

**Files:**
- Modify: `docs/context/MO_Frontend.md`
- Modify: `docs/context/MO_DevPlan.md`

**Interfaces:**
- Produces: documented M16-A completion evidence and stable interfaces for M16-B.

- [ ] **Step 1: Run the complete frontend verification**

```powershell
cd apps/web
npm.cmd run test
npm.cmd run lint
npm.cmd run build
```

Expected: all tests PASS, ESLint exits 0, TypeScript/Vite build exits 0.

- [ ] **Step 2: Search for forbidden routing patterns**

Run:

```powershell
rg -n "pathname\.includes|endsWith\('/report|to=\{?`?/tasks/|href: '/history'" src
```

Expected: no active layout/page-mode routing and no internal navigation strings in migrated files. Any legitimate external `href` is reviewed individually.

- [ ] **Step 3: Update context documentation**

Mark only M16-A foundations complete. Record the exact verification counts and commands. Keep Agent, Artifacts/Report V3 UI, and `/welcome` labeled incomplete until their subprojects pass.

- [ ] **Step 4: Commit**

```powershell
git add docs/context/MO_Frontend.md docs/context/MO_DevPlan.md
git commit -m "docs: record M16-A routing foundation"
```

## M16-A Completion Gate

- Object routing is the only routing system.
- Canonical path builders and TaskStatus mapping have exhaustive tests.
- `/agent/*` and `/tasks/*` have independent layouts and error boundaries.
- Existing task flows remain reachable through new canonical routes.
- Legacy bookmarks redirect without loops or duplicate implementations.
- M16-B may begin only after the complete verification passes.
