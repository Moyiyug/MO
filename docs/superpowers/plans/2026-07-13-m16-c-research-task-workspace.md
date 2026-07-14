# M16-C Research Task Workspace Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the canonical Research Task workspace, migrate legacy task pages into feature boundaries, and expose M14 ResearchArtifacts, evidence relationships, report versions, quality gates, feedback, and targeted regeneration.

**Architecture:** TaskLayout owns task context and stage navigation; thin route modules delegate to domain feature views. M14 APIs are mirrored as typed TanStack Query resources. Markdown is a sanitized projection of versioned ReportSnapshot data and never becomes a second truth source.

**Tech Stack:** React 19, TypeScript 6, React Router 7, TanStack Query 5, Zustand 5, React Flow 12, Motion 12, SafeMarkdown, Vitest, Testing Library.

## Global Constraints

- Requires completed M16-A and M16-B checkpoints.
- Implements P-001 through P-009, P-011, F-018 through F-020, and preserves F-001 through F-015 behavior.
- GET report/artifact/evidence endpoints remain side-effect free.
- Non-pending claims keep evidence links; pending and weak/missing evidence remain visible.
- Quality blockers cannot be hidden by aggregate score.
- Regeneration creates new versions and preserves feedback/history.
- All internal navigation consumes `routePaths`; no pathname view-mode logic.

---

### Task 1: Mirror ResearchArtifact and Report V3 contracts

**Files:**
- Create: `apps/web/src/types/researchArtifact.ts`
- Create: `apps/web/src/types/reportV3.ts`
- Modify: `apps/web/src/types/index.ts`
- Test: `apps/web/src/types/researchArtifact.test.ts`
- Test: `apps/web/src/types/reportV3.test.ts`

**Interfaces:**
- Produces: exact M14 enums and envelopes for six payloads, artifact summaries/diffs, snapshots, quality evaluations, regeneration requests/results, and confirmation requests.

- [ ] **Step 1: Write failing fixture/type tests**

Create one valid fixture per artifact payload and one blocked `ReportQualityEvaluation`. Assert canonical artifact and section key arrays are exact and ordered.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/types/researchArtifact.test.ts src/types/reportV3.test.ts`

Expected: FAIL.

- [ ] **Step 3: Implement exact type mirrors**

Use discriminated unions:

```ts
export type ResearchArtifact =
  | ArtifactEnvelope<'research_brief', ResearchBriefPayload>
  | ArtifactEnvelope<'research_landscape', ResearchLandscapePayload>
  | ArtifactEnvelope<'evidence_map', EvidenceMapPayload>
  | ArtifactEnvelope<'method_assessment', MethodAssessmentPayload>
  | ArtifactEnvelope<'experiment_plan', ExperimentPlanPayload>
  | ArtifactEnvelope<'decision_memo', DecisionMemoPayload>
```

Mirror backend snake_case fields exactly. Preserve `ReportClaim`, evidence IDs, provenance, supersedes IDs, quality issue fields, and canonical section keys.

- [ ] **Step 4: Verify types**

Run: `npm.cmd exec vitest run src/types/researchArtifact.test.ts src/types/reportV3.test.ts`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add apps/web/src/types/researchArtifact.ts apps/web/src/types/reportV3.ts apps/web/src/types/index.ts apps/web/src/types/*.test.ts
git commit -m "feat(web): mirror M14 artifact and report contracts"
```

---

### Task 2: Add artifact and Report V3 API resources

**Files:**
- Create: `apps/web/src/api/artifacts.ts`
- Create: `apps/web/src/api/reportV3.ts`
- Test: `apps/web/src/api/artifacts.test.ts`
- Test: `apps/web/src/api/reportV3.test.ts`
- Modify: `apps/web/src/api/report.ts`

**Interfaces:**
- Produces: `artifactKeys`, `reportV3Keys`, read hooks, compare hooks, regeneration hooks, snapshot confirmation, and precise invalidation.

- [ ] **Step 1: Write failing URL/body tests**

Mock fetch and assert exact contracts for artifact index/detail/version/history/compare/regenerate; report versions/version/quality/section regenerate/confirm. Assert regeneration bodies contain `base_version`, `feedback`, and `idempotency_key`.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/api/artifacts.test.ts src/api/reportV3.test.ts`

Expected: FAIL.

- [ ] **Step 3: Implement resource functions and hooks**

Encode task, artifact, and section segments. Artifact regeneration invalidates only its type index/detail/history plus report versions/quality. Section regeneration invalidates its primary artifact plus report versions/quality. Confirmation sends `{ snapshot_version }` and invalidates task/report resources only after success.

- [ ] **Step 4: Keep legacy report compatibility one-way**

Retain existing `fetchReport` only for the legacy projection still returned by the backend. New routes read snapshots/quality through `reportV3.ts`; do not extend legacy `ReportResponse` with a second artifact model.

- [ ] **Step 5: Verify APIs**

Run: `npm.cmd exec vitest run src/api/artifacts.test.ts src/api/reportV3.test.ts`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add apps/web/src/api/artifacts.ts apps/web/src/api/reportV3.ts apps/web/src/api/artifacts.test.ts apps/web/src/api/reportV3.test.ts apps/web/src/api/report.ts
git commit -m "feat(web): add artifact and Report V3 APIs"
```

---

### Task 3: Migrate Task list and creation routes

**Files:**
- Modify: `apps/api/mo_api/models/task.py`
- Modify: `apps/api/mo_api/storage/repositories.py`
- Test: `apps/api/mo_api/tests/integration/test_tasks_api.py`
- Modify: `apps/web/src/types/task.ts`
- Create: `apps/web/src/features/tasks/TaskListView.tsx`
- Create: `apps/web/src/features/tasks/TaskCreateView.tsx`
- Create: `apps/web/src/features/tasks/components/TaskListItem.tsx`
- Create: `apps/web/src/features/tasks/components/TaskFilters.tsx`
- Create: `apps/web/src/app/routes/TaskListRoute.tsx`
- Create: `apps/web/src/app/routes/TaskCreateRoute.tsx`
- Test: `apps/web/src/features/tasks/TaskListView.test.tsx`
- Test: `apps/web/src/features/tasks/TaskCreateView.test.tsx`
- Modify: `apps/web/src/app/router.tsx`

**Interfaces:**
- Consumes: existing task hooks, `getTaskPrimaryRoute`, `routePaths`, existing NodeEvent timestamps.
- Produces: `TaskResponse.updated_at`, `/tasks`, and `/tasks/new` without History/TaskCreate page coupling.

- [ ] **Step 1: Write the failing last-activity API test**

Extend the existing tasks API integration test: create a task, persist a later `NodeEvent`, request the task list/page, and assert `updated_at` equals the later event time. A task with no event must return `created_at` as `updated_at`. This is a read projection only and adds no database column or migration.

- [ ] **Step 2: Run the backend test to verify it fails**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_tasks_api.py -q`

Expected: FAIL because `TaskResponse` has no `updated_at` field.

- [ ] **Step 3: Implement last activity without a new truth source**

Add `updated_at: datetime` to `TaskResponse`. In `TaskRepository`, compute the latest timestamp as `max(task.created_at, latest NodeEvent.created_at)` for list/page/get mappings, falling back to `created_at`. Do not add a mutable frontend or database status clock. Mirror the required string field in `apps/web/src/types/task.ts`.

- [ ] **Step 4: Verify the backend projection**

Run: `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_tasks_api.py -q`

Expected: PASS.

- [ ] **Step 5: Write failing frontend behavior tests**

Assert list ordering, search/filter, canonical open action, executing-delete guard, rerun → Plan route, optional repo URLs, conservative permissions, create → Plan route, and advanced settings collapsed by default.

- [ ] **Step 6: Verify frontend failure**

Run: `npm.cmd exec vitest run src/features/tasks/TaskListView.test.tsx src/features/tasks/TaskCreateView.test.tsx`

Expected: FAIL.

- [ ] **Step 7: Extract the views**

Move business UI out of `HistoryPage.tsx` and `TaskCreatePage.tsx`. Keep mutations and dialogs in feature views; route modules only render them. All status copy comes from `uiCopy.ts` and internal URLs from `routePaths`. Display `updated_at` as the latest activity time and `created_at` only in secondary metadata.

- [ ] **Step 8: Mount canonical routes**

Replace temporary planned elements at `/tasks` and `/tasks/new`. Keep `/history` redirect-only.

- [ ] **Step 9: Verify focused flows**

Run: `npm.cmd exec vitest run src/features/tasks`

Expected: PASS.

- [ ] **Step 10: Commit**

```powershell
git add apps/api/mo_api/models/task.py apps/api/mo_api/storage/repositories.py apps/api/mo_api/tests/integration/test_tasks_api.py apps/web/src/types/task.ts apps/web/src/features/tasks apps/web/src/app/routes/TaskListRoute.tsx apps/web/src/app/routes/TaskCreateRoute.tsx apps/web/src/app/router.tsx
git commit -m "refactor(web): migrate task list and creation"
```

---

### Task 4: Decompose Plan and Workflow routes

**Files:**
- Create: `apps/web/src/features/plan/PlanReviewView.tsx`
- Create: `apps/web/src/features/plan/components/PlanReadiness.tsx`
- Create: `apps/web/src/features/plan/components/RepoCandidatePanel.tsx`
- Create: `apps/web/src/features/plan/components/PlanStepList.tsx`
- Create: `apps/web/src/features/plan/components/RubricEditor.tsx`
- Create: `apps/web/src/features/workflow/WorkflowView.tsx`
- Create: `apps/web/src/features/workflow/components/WorkflowStatusGuide.tsx`
- Create: `apps/web/src/app/routes/TaskPlanRoute.tsx`
- Create: `apps/web/src/app/routes/TaskWorkflowRoute.tsx`
- Test: `apps/web/src/features/plan/PlanReadiness.test.tsx`
- Test: `apps/web/src/features/workflow/WorkflowView.test.tsx`
- Modify: `apps/web/src/app/router.tsx`

**Interfaces:**
- Produces: plan readiness model, thin Plan/Workflow routes, existing React Flow graph reuse, authoritative waiting-user drawer.

- [ ] **Step 1: Write failing Plan readiness tests**

Assert no repository, unanswered required clarification, and waiting approval each produce the correct blocker and primary action; approved plan produces a Workflow link but never starts execution automatically.

- [ ] **Step 2: Write failing Workflow tests**

Assert SSE `waiting_user` opens the matching detail/approval action, mutation success waits for SSE/query reconciliation, replan links to Plan, and report-ready links to Report.

- [ ] **Step 3: Verify failure**

Run: `npm.cmd exec vitest run src/features/plan src/features/workflow/WorkflowView.test.tsx`

Expected: FAIL.

- [ ] **Step 4: Extract Plan feature units**

Move candidate persistence, clarification form, step enable/disable, rubric validation, risk display, and plan approval into focused components. Keep `usePlanDraftStore` UI-only and write every server change through existing mutations.

- [ ] **Step 5: Extract Workflow feature units**

Reuse `buildGraph`, `StepNode`, and `WorkflowNodeDetailPanel`. Move subscription ownership into `WorkflowView`; keep monotonic sequence and cleanup behavior from the existing implementation. The graph shows short labels; details stay in the drawer.

- [ ] **Step 6: Mount routes and verify**

Run: `npm.cmd exec vitest run src/features/plan src/features/workflow`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add apps/web/src/features/plan apps/web/src/features/workflow apps/web/src/app/routes/TaskPlanRoute.tsx apps/web/src/app/routes/TaskWorkflowRoute.tsx apps/web/src/app/router.tsx
git commit -m "refactor(web): decompose plan and workflow routes"
```

---

### Task 5: Implement ResearchArtifacts navigation and regeneration

**Files:**
- Create: `apps/web/src/features/research-artifacts/ResearchArtifactsView.tsx`
- Create: `apps/web/src/features/research-artifacts/artifactPresentation.ts`
- Create: `apps/web/src/features/research-artifacts/components/ArtifactTypeNav.tsx`
- Create: `apps/web/src/features/research-artifacts/components/ArtifactVersionPicker.tsx`
- Create: `apps/web/src/features/research-artifacts/components/ArtifactProvenance.tsx`
- Create: `apps/web/src/features/research-artifacts/components/ArtifactPayloadView.tsx`
- Create: `apps/web/src/features/research-artifacts/components/ArtifactRegenerateDialog.tsx`
- Create: `apps/web/src/features/tasks/components/RepoDetailDrawer.tsx`
- Create: `apps/web/src/app/routes/TaskArtifactsRoute.tsx`
- Test: `apps/web/src/features/research-artifacts/ResearchArtifactsView.test.tsx`
- Test: `apps/web/src/features/research-artifacts/artifactPresentation.test.ts`
- Test: `apps/web/src/features/tasks/components/RepoDetailDrawer.test.tsx`
- Modify: `apps/web/src/app/router.tsx`

**Interfaces:**
- Produces: six artifact presentations, version navigation, evidence/claim links, safe provenance display, and feedback-preserving regeneration.

- [ ] **Step 1: Write failing presentation tests**

Assert each artifact type maps to a user label and structured renderer. Assert claims retain labels/evidence; contradictions, gaps, unknowns, limitations, and falsification criteria cannot be omitted. Assert repository entities open a drawer that shows RepoCard summary, dependencies, entrypoints, tests/examples, risks, and evidence links required by P-004.

- [ ] **Step 2: Write failing regeneration tests**

Assert dialog states that a new version will be created, requires nonblank feedback, sends current `base_version` and one idempotency key, and selects returned new version after success.

- [ ] **Step 3: Verify failure**

Run: `npm.cmd exec vitest run src/features/research-artifacts`

Expected: FAIL.

- [ ] **Step 4: Implement artifact views**

Render payloads by discriminant rather than JSON dumping. Technical IDs live in collapsible details. Evidence links open the canonical Evidence route with a search parameter such as `?evidence=ev-id`; route path remains built by `routePaths`.

`RepoDetailDrawer` queries the existing `/repos` resource on demand, selects by repository ID, and keeps missing fields visibly pending. It does not add a new repository route or copy repository data into Zustand.

- [ ] **Step 5: Mount and verify**

Run: `npm.cmd exec vitest run src/features/research-artifacts`

Expected: PASS for all six artifact fixtures.

- [ ] **Step 6: Commit**

```powershell
git add apps/web/src/features/research-artifacts apps/web/src/app/routes/TaskArtifactsRoute.tsx apps/web/src/app/router.tsx
git commit -m "feat(web): add ResearchArtifacts workspace"
```

---

### Task 6: Implement the canonical Evidence workspace

**Files:**
- Create: `apps/web/src/features/evidence/EvidenceView.tsx`
- Create: `apps/web/src/features/evidence/evidenceFilters.ts`
- Create: `apps/web/src/features/evidence/components/EvidenceFilterBar.tsx`
- Create: `apps/web/src/features/evidence/components/EvidenceList.tsx`
- Create: `apps/web/src/features/evidence/components/EvidenceRelationshipPanel.tsx`
- Create: `apps/web/src/app/routes/TaskEvidenceRoute.tsx`
- Test: `apps/web/src/features/evidence/evidenceFilters.test.ts`
- Test: `apps/web/src/features/evidence/EvidenceView.test.tsx`
- Modify: `apps/web/src/app/router.tsx`

**Interfaces:**
- Consumes: existing evidence API, artifact claims, query-string selection.
- Produces: source/strength/claim/artifact filters and bidirectional evidence emphasis.

- [ ] **Step 1: Write failing filter tests**

Assert source and strength filters combine with text search; `weak` and `missing` are never filtered out by default; an `?evidence=` target remains visible and focused.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/features/evidence`

Expected: FAIL.

- [ ] **Step 3: Implement filters and relationship panel**

Keep filtered results derived with pure functions. Relationship panel displays linked claim labels and artifact context; missing linked objects show a recoverable warning rather than dropping the relation.

- [ ] **Step 4: Mount and verify**

Run: `npm.cmd exec vitest run src/features/evidence`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add apps/web/src/features/evidence apps/web/src/app/routes/TaskEvidenceRoute.tsx apps/web/src/app/router.tsx
git commit -m "feat(web): add canonical Evidence workspace"
```

---

### Task 7: Migrate Comparison and implement Report V3 review

**Files:**
- Create: `apps/web/src/features/comparison/ComparisonView.tsx`
- Create: `apps/web/src/features/report/ReportOverviewView.tsx`
- Create: `apps/web/src/features/report/ReportSectionReviewView.tsx`
- Create: `apps/web/src/features/report/components/ReportVersionPicker.tsx`
- Create: `apps/web/src/features/report/components/QualityGatePanel.tsx`
- Create: `apps/web/src/features/report/components/ReportSectionNav.tsx`
- Create: `apps/web/src/features/report/components/SectionRegenerateDialog.tsx`
- Create: `apps/web/src/features/report/components/ReportConfirmBar.tsx`
- Create: `apps/web/src/app/routes/TaskComparisonRoute.tsx`
- Create: `apps/web/src/app/routes/TaskReportRoute.tsx`
- Create: `apps/web/src/app/routes/TaskReportSectionRoute.tsx`
- Test: `apps/web/src/features/report/QualityGatePanel.test.tsx`
- Test: `apps/web/src/features/report/ReportSectionReviewView.test.tsx`
- Modify: `apps/web/src/app/router.tsx`

**Interfaces:**
- Produces: canonical Comparison, snapshot/version/quality review, section review/regeneration, and gate-aware confirmation.

- [ ] **Step 1: Write failing quality tests**

Assert six dimensions render, blocking issues appear before aggregate score, blocked snapshots disable confirmation, pending warnings remain visible, and affected artifact/claim/evidence links are actionable.

- [ ] **Step 2: Write failing section tests**

Assert section key comes from route params, Markdown uses `SafeMarkdown`, claims/evidence remain visible, regeneration creates a new version, and version selection refetches exact snapshot data.

- [ ] **Step 3: Verify failure**

Run: `npm.cmd exec vitest run src/features/report`

Expected: FAIL.

- [ ] **Step 4: Migrate Comparison**

Extract existing weighting logic and evidence/limitations display into `ComparisonView`. Use route paths and keep total-weight validation before mutation.

- [ ] **Step 5: Implement Report V3 overview and section review**

Use snapshot/version/quality hooks. Overview presents summary, current version, gate result, warnings, and section navigation. Section review renders one canonical section, claims, evidence, feedback dialog, and returned version. Confirmation sends the selected snapshot version and remains disabled when quality is blocked.

- [ ] **Step 6: Mount routes and verify**

Run: `npm.cmd exec vitest run src/features/comparison src/features/report`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add apps/web/src/features/comparison apps/web/src/features/report apps/web/src/app/routes/TaskComparisonRoute.tsx apps/web/src/app/routes/TaskReportRoute.tsx apps/web/src/app/routes/TaskReportSectionRoute.tsx apps/web/src/app/router.tsx
git commit -m "feat(web): deliver Report V3 review workspace"
```

---

### Task 8: Implement the Settings route

**Files:**
- Create: `apps/web/src/api/models.ts`
- Test: `apps/web/src/api/models.test.ts`
- Create: `apps/web/src/types/modelCapabilities.ts`
- Create: `apps/web/src/features/settings/SettingsView.tsx`
- Create: `apps/web/src/features/settings/components/ModelCapabilityList.tsx`
- Create: `apps/web/src/features/settings/components/PermissionDefaults.tsx`
- Create: `apps/web/src/app/routes/SettingsRoute.tsx`
- Test: `apps/web/src/features/settings/SettingsView.test.tsx`
- Modify: `apps/web/src/app/router.tsx`

**Interfaces:**
- Consumes: existing `GET /api/models/capabilities`; frontend-safe permission defaults.
- Produces: P-008 read-only model capability/configuration guidance without keys or secret values.

- [ ] **Step 1: Write failing API and view tests**

Assert the capability request uses `/api/models/capabilities`; the UI shows profile labels/capability tags and whether configuration is available, but never renders model keys, environment values, base URLs, or tokens. Assert default permission guidance remains conservative and is labeled as guidance rather than persisted settings.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/api/models.test.ts src/features/settings/SettingsView.test.tsx`

Expected: FAIL.

- [ ] **Step 3: Implement typed model-capability reads**

Mirror the current safe response fields from the backend router. If the backend marks a capability unavailable, show its provided actionable configuration hint without exposing profile internals.

- [ ] **Step 4: Implement and mount Settings**

Render capability groups, conservative permission defaults, report-language guidance, and local-storage/database hints from documented safe copy. Do not create a mutation because the current backend exposes no persisted settings write contract.

- [ ] **Step 5: Verify and commit**

Run: `npm.cmd exec vitest run src/api/models.test.ts src/features/settings/SettingsView.test.tsx`

Expected: PASS.

```powershell
git add apps/web/src/api/models.ts apps/web/src/api/models.test.ts apps/web/src/types/modelCapabilities.ts apps/web/src/features/settings apps/web/src/app/routes/SettingsRoute.tsx apps/web/src/app/router.tsx
git commit -m "feat(web): add safe Settings workspace"
```

---

### Task 9: Remove legacy task page modes and verify M16-C

**Files:**
- Delete after verified unused: `apps/web/src/pages/HistoryPage.tsx`
- Delete after verified unused: `apps/web/src/pages/TaskCreatePage.tsx`
- Delete after verified unused: `apps/web/src/pages/PlanReviewPage.tsx`
- Delete after verified unused: `apps/web/src/pages/WorkflowPage.tsx`
- Delete after verified unused: `apps/web/src/pages/ComparisonPage.tsx`
- Delete after verified unused: `apps/web/src/pages/ReportPage.tsx`
- Delete after verified unused: obsolete `apps/web/src/features/report/components/*` legacy pathname-view components
- Modify: `apps/web/tests/*.test.mjs`
- Modify: `docs/context/MO_Frontend.md`
- Modify: `docs/context/MO_DevPlan.md`

- [ ] **Step 1: Prove files are unused before deleting**

Run `rg` for every page/component export and delete only when no production import remains. Preserve `SafeMarkdown`, claim/evidence primitives, and any component consumed by new views.

- [ ] **Step 2: Replace legacy source-shape tests**

Update Node contract tests to assert canonical routes, routePaths use, sanitized Markdown, evidence labels, and absence of pathname view modes.

- [ ] **Step 3: Run complete verification**

```powershell
cd apps/web
npm.cmd run test
npm.cmd run lint
npm.cmd run build
```

Expected: PASS.

- [ ] **Step 4: Run forbidden-pattern checks**

Run:

```powershell
rg -n "getReportViewMode|pathname\.includes|report/full|report/data|report/evidence|/history" src
```

Expected: legacy strings exist only inside explicit redirect configuration, if present.

- [ ] **Step 5: Update context and commit**

Record exact verification counts and mark M16-C complete; keep Welcome/WebGL marked incomplete.

```powershell
git add apps/web docs/context/MO_Frontend.md docs/context/MO_DevPlan.md
git commit -m "refactor(web): complete M16 research task workspace"
```

## M16-C Completion Gate

- Every canonical Task route is implemented and independently loadable.
- ResearchArtifacts and Report V3 expose versions, provenance, quality, feedback, and targeted regeneration.
- `waiting_user`, pending, weak/missing evidence, contradictions, and blockers remain visible.
- Legacy pathname view modes and giant route pages are removed.
- Full frontend tests, lint, and build pass offline.
