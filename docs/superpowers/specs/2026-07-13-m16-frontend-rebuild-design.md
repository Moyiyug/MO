# M16 Frontend and Routing Rebuild Design

**Status:** User-approved design sections, pending written-spec review

**Date:** 2026-07-13

**Milestone:** M16

**PRD coverage:** P-001 through P-011, F-016 through F-020, R-001 through R-004

## 1. Goal

Rebuild MO's frontend as two parallel, guided workbenches:

- an Agent conversation workspace for exploration and typed tool use;
- a fixed Research Task workspace for plan approval, durable execution, evidence, research artifacts, and report review.

The rebuild must remove pathname-driven page modes, scattered URLs, and oversized route pages while preserving the backend as the only source of task, conversation, approval, evidence, artifact, and report state.

The visual identity combines two deliberately different intensities:

- **A — readable research workstation:** stable grids, restrained blueprint ornament, high information clarity;
- **B — expressive product presentation:** high-contrast blue/black/white compositions, angled masks, layered motion, and spatial storytelling.

B is reserved for `/welcome`, new/empty entry states, and short state transitions. A governs conversation, planning, workflow, evidence, artifacts, comparison, report, and settings surfaces.

## 2. Product and Safety Constraints

- R-001 remains authoritative: fixed tasks enter PlanMode and execute only after plan approval.
- R-002 remains authoritative: unresolved goals, evidence conflicts, permissions, and high-risk actions stop for user input.
- R-003 remains visible in the UI: `fact | inference | recommendation | pending` labels and evidence relationships cannot be hidden.
- R-004 remains server-controlled: dependency installation, shell, downloads, private repositories, paid APIs, long jobs, and final strong recommendations require approval.
- `waiting_user` is visually prominent and blocks optimistic progression.
- TanStack Query owns server state. Zustand stores only drafts, selections, panel state, and other local UI preferences.
- Agent and Task event streams, stores, and layouts remain separate.
- Markdown remains sanitized. WebGL and decorative layers never contain required content or controls.
- API base URLs continue to come only from `VITE_API_BASE_URL`.
- No model name, base URL, API key, token, or secret is stored or displayed by the frontend.

## 3. Route Architecture

`App.tsx` becomes a thin application entry. `createBrowserRouter` is configured in `app/router.tsx`; path construction is centralized in `app/routePaths.ts`; route loaders and canonical status decisions live in `app/routeLoaders.ts`.

```text
GlobalShell
├─ /welcome
├─ AgentLayout
│  ├─ /agent/new
│  └─ /agent/:conversationId
├─ TaskLayout
│  ├─ /tasks
│  ├─ /tasks/new
│  └─ /tasks/:taskId
│     ├─ plan
│     ├─ workflow
│     ├─ artifacts
│     ├─ evidence
│     ├─ comparison
│     ├─ report
│     └─ report/:sectionKey
└─ /settings
```

Routing behavior:

- `/` redirects to `/agent/new` as required by the M16 canonical route contract.
- `/welcome` is an optional product presentation route; it never blocks direct product use.
- The MO brand mark links to `/welcome`; Agent, Research Tasks, and Settings remain explicit global destinations.
- `/tasks/:taskId` loads the task and redirects through the single `getTaskPrimaryRoute(task)` mapping.
- `/history` redirects to `/tasks`.
- `/tasks/:taskId/report/full` redirects to `/tasks/:taskId/report`.
- `/tasks/:taskId/report/data` redirects to `/tasks/:taskId/artifacts`.
- Legacy report evidence and section-data URLs redirect to the nearest canonical evidence, artifact, report, or section route; no legacy page implementation remains mounted.
- Agent and Task routes have independent loading, not-found, error, and recovery boundaries.
- Route components only bind parameters, loaders, and feature containers. Forms, timelines, graphs, readers, and multi-resource orchestration live under `features/*`.

## 4. Layouts and Navigation

### 4.1 GlobalShell

Global navigation contains only Agent, Research Tasks, and Settings. It owns the MO brand link, responsive frame, global error presentation, and route transition container. It does not inspect pathname substrings.

### 4.2 AgentLayout

Desktop uses a two-column layout:

```text
collapsible conversation list | message timeline + composer
                              | contextual right drawer on demand
```

The right drawer overlays the main area only when the user opens a linked task, artifact, evidence item, or tool detail. It is not persistently mounted as a third column. On mobile, the conversation list and context drawer enter from opposite sides while the timeline remains full width.

### 4.3 TaskLayout

Desktop uses a left stage rail, fixed top status guide, central work area, and on-demand right detail drawer. The stage rail is:

```text
Plan → Workflow → Artifacts → Evidence → Comparison → Report
```

The rail reflects backend state and resource availability. It never marks an unavailable resource complete. On mobile it becomes a compact stage selector. The top guide shows current status, blocking reason, and exactly one primary action.

## 5. Visual System

The visual concept is **Dynamic Research Atlas / 动态研究图谱**. It adopts visual grammar from the supplied references—high-key white and pale-gray fields, cobalt structural lines, sparse ink-black transitions, coordinate marks, numbered joints, scanned texture, asymmetric editorial type, and line-to-fill motion—without copying characters, logos, branded fonts, or copyrighted assets. The detailed M16-B/C/D visual contract is defined in `2026-07-14-m16-dynamic-research-atlas-design.md`.

Core tokens and rules:

- cold white, ink black, deep ocean blue, and electric cyan form the identity palette;
- amber, red, emerald, and slate remain reserved for product status semantics;
- fine grids, coordinate points, numbered rings, links, cropped planes, and subtle noise provide structure;
- Chinese body copy uses a readable system sans-serif stack;
- headings use weight, scale, spacing, and controlled width instead of novelty typefaces;
- cards rely on borders, cut corners, whitespace, and sectional rhythm rather than excessive radius and shadow;
- decorative layers use `pointer-events: none`, `aria-hidden`, and never overlap controls or long-form reading.

A-style work surfaces are rectilinear and stable. B-style entry surfaces may use angled masks, strong contrast, layered depth, and spatial motion. Once a user starts a conversation or opens task content, the composition contracts from B into A.

## 6. Motion System

Motion is tied to navigation, explicit interaction, or authoritative backend state. It must not simulate work that the backend has not reported.

| Surface or event | Motion behavior |
|---|---|
| `/welcome` first frame | Blue spatial slices assemble from opposite sides; the MO wordmark briefly offsets and resolves; grid and evidence lines move at different depths. |
| `/welcome` chapter entry | The prior chapter exits through an angled mask; title, nodes, and linework enter with 60–90 ms staggering. |
| `/agent/new` | Lightweight Canvas/CSS nodes drift near the composer; focus pulls lines toward the input. |
| First message submission | The entry composition contracts into the stable conversation workspace and the submitted text becomes the first timeline item. |
| Assistant streaming | Text follows real delta events; tool and skill cards expand along the timeline. |
| `waiting_user` | One amber rail pulse and one approval-card entrance occur, then the surface remains still. |
| Task entry | The stage rail draws once from top to bottom and the current stage settles into place. |
| Workflow event | A running edge flows; completion stops the flow and changes its semantic state; failure produces one short displacement. |
| Artifact change | Old and new versions exchange laterally; changed fields receive temporary emphasis. |
| Claim-to-evidence navigation | A transient connector and target highlight expose the relationship. |
| Report section change | A restrained horizontal page transition preserves reading position and hierarchy. |
| Route change | GlobalShell stays fixed while the work area transitions 160–220 ms with opacity and slight position. |

Reading surfaces stop moving after entry. Tables, forms, approval text, report prose, and evidence excerpts do not tilt or continuously drift.

`prefers-reduced-motion` converts parallax, stagger, sweep, and displacement to static composition or short opacity changes while preserving visible state transitions.

## 7. `/welcome` WebGL Experience

`/welcome` is the only route with a complete WebGL scene. It uses `three`, `@react-three/fiber` major version 9 for React 19, and selected `@react-three/drei` helpers. The existing `motion` dependency drives scroll progress and DOM transitions. The WebGL bundle is route-lazy and excluded from workbench entry bundles.

The four scroll chapters are:

1. **Ask a question:** incomplete text fragments, search nodes, and disconnected lines establish an open problem.
2. **Plan before execution:** nodes attach to a stage structure and links draw in sequence.
3. **Build evidence:** the camera travels through a claim/evidence network whose shapes and labels distinguish facts, inferences, recommendations, and pending claims.
4. **Form a decision:** scattered structures resolve into a research blueprint with two DOM calls to action: Start a Conversation and Create a Research Task.

The scene uses procedural geometry, lines, text planes, and abstract particles. It requires no character model or third-party visual asset.

Performance and fallback requirements:

- DOM headings and controls render before the scene and remain independent of Canvas.
- DPR, particle count, effects, and geometry density adapt to observed performance.
- rendering pauses when the route is hidden, the tab is backgrounded, or the canvas is not visible;
- mobile uses fewer depth layers and particles rather than scaling the desktop scene unchanged;
- reduced-motion uses fixed cameras and static chapter compositions;
- initialization or context failure falls back to a visually equivalent static blueprint background;
- blur, bloom, depth of field, and shadow cost remain bounded so DOM copy stays crisp.

Adding these dependencies is an R-004 implementation approval item. Design approval does not install them.

## 8. Agent Workspace

The Agent workspace contains the following bounded units:

- `ConversationSidebar`: create, search, paginate, show status, and archive conversations;
- `MessageTimeline`: render persisted messages in server `seq` order;
- `AgentComposer`: keep the local draft and submit with an idempotency key;
- `AssistantStream`: project `assistant.delta` events until persisted completion is available;
- `ToolCallCard`: show business action, skill, status, result summary, task/evidence links, and next action without exposing raw arguments by default;
- `ApprovalCard`: show reason, risk, impact, required action, and approve/reject controls;
- `ContextDrawer`: query a linked Task, ResearchArtifact, EvidenceItem, or tool detail on demand;
- route and feature error boundaries for missing, archived, disconnected, conflicted, and retryable states.

Conversation data flow:

```text
POST message with idempotency key
→ receive accepted message/turn identifiers
→ subscribe to conversation SSE from lastEventSeq
→ project deltas, tool states, and approval states
→ receive assistant.completed
→ refetch conversation and messages
→ persisted server messages become authoritative
```

An active turn disables duplicate submission. Reconnection resumes from the last confirmed event sequence and never resends a successful message or tool call. Agent-created or Agent-advanced tasks appear as canonical Task links; the fixed workflow is never embedded as a hidden chat mode.

## 9. Research Task Workspace

### 9.1 Task list and creation

- `/tasks` replaces History and prioritizes goal, status, updated time, and next action; it supports search, filters, rerun, and permitted deletion.
- `/tasks/new` prioritizes the research goal and source inputs. Templates, permissions, and runtime constraints are progressively disclosed.

### 9.2 Plan and workflow

- Plan prioritizes missing repositories, clarifications, and approval blockers. Candidates, steps, risks, and rubric weights are separate readable regions.
- Workflow keeps React Flow nodes concise. Inputs, outputs, logs, evidence, errors, and approval controls live in a right drawer.
- SSE and task queries remain authoritative; mutations do not optimistically complete nodes.

### 9.3 Research artifacts and evidence

- Artifacts provide first-class navigation for ResearchBrief, ResearchLandscape, EvidenceMap, MethodAssessment, ExperimentPlan, and DecisionMemo.
- Each artifact shows version, provenance, evidence coverage, contradictions, gaps, pending claims, and available history.
- Targeted regeneration explicitly states that it creates a new version and preserves prior versions and feedback.
- Evidence supports source, strength, claim, and artifact filters and bidirectional relationship navigation.

### 9.4 Comparison and report

- Comparison prioritizes ranking, scenario differences, limitations, and evidence. Weight editing makes the total constraint explicit.
- Report overview shows snapshot version, quality result, critical blockers, key findings, and sanitized Markdown preview.
- `/report/:sectionKey` owns section review, feedback, evidence context, and targeted regeneration.
- GET endpoints remain side-effect free. Generation, regeneration, confirmation, and approval are explicit mutations.
- A blocking quality issue prevents confirmation regardless of aggregate score and is linked to the affected artifact, claim, or evidence when possible.

## 10. API and State Boundaries

New typed frontend API modules mirror the completed M14/M15 contracts:

- conversation create/list/detail/archive;
- message pagination and idempotent submission;
- conversation event subscription and approval decisions;
- artifact index/detail/version history/diff/regeneration;
- report snapshot versions, version detail, quality evaluation, section regeneration, confirmation, and export.

Query keys are resource-specific. Mutations invalidate only affected conversation, task, artifact, evidence, snapshot, quality, or report resources. Zustand is limited to conversation drafts, open cards, selected workflow node, selected artifact tab, drawer state, and UI preferences.

Task and conversation SSE controllers remain distinct. A completed stream always reconciles against persisted API data.

## 11. Error and Recovery Design

- Each route has a recovery-oriented error boundary.
- API failures use the shared `MOError` parser and expose only safe backend detail, code, next action, and resolution.
- SSE disconnect displays reconnecting state without marking the operation failed.
- Missing, empty, archived, conflict, approval, quality-blocked, and WebGL-fallback states have distinct presentations.
- A report confirmation error navigates or focuses the critical blocker instead of displaying only an aggregate message.
- Destructive actions require confirmation. High-risk actions preserve the backend approval boundary.
- No frontend error includes raw tool arguments, secret-like fields, absolute paths, or stack traces.

## 12. Component and File Boundaries

Target structure:

```text
apps/web/src/
  app/
    router.tsx
    routePaths.ts
    routeLoaders.ts
    layouts/
      GlobalShell.tsx
      AgentLayout.tsx
      TaskLayout.tsx
    routes/
  api/
    conversations.ts
    conversationEvents.ts
    artifacts.ts
    reportV3.ts
  features/
    welcome/
    agent/
    tasks/
    plan/
    workflow/
    research-artifacts/
    evidence/
    comparison/
    report/
    settings/
  components/
    ui/
    common/
  stores/
  types/
```

Existing reusable UI primitives, `SafeMarkdown`, evidence/claim components, StatusGuide concepts, and workflow graph utilities are retained where they match the new boundaries. Old large pages are decomposed only as their route migrates; unrelated backend or UI primitive rewrites are out of scope.

## 13. Migration Strategy

Implementation is foundation-first and remains buildable after every slice:

1. freeze typed frontend API/type contracts and add route infrastructure;
2. add GlobalShell, AgentLayout, TaskLayout, route boundaries, and redirects;
3. implement the Agent workspace;
4. migrate Task list, creation, Plan, and Workflow;
5. implement Artifacts, Evidence, Comparison, and Report V3;
6. implement `/welcome` WebGL and finish visual/motion polish;
7. remove pathname branching, scattered internal URLs, and obsolete route modes;
8. run full route, interaction, responsive, accessibility, test, lint, and build regression.

Each migrated route replaces its legacy implementation. There is no long-lived second route or state system.

### 13.1 Implementation decomposition

M16 is too broad for one safe implementation plan. Execution is divided into four reviewable subprojects that share this approved design:

1. **M16-A — Route and design foundations:** typed paths/loaders, object router, GlobalShell, layouts, redirects, base visual tokens, and route tests.
2. **M16-B — Agent workspace:** conversation APIs/types, SSE controller, two-column conversation UI, tool/approval cards, context drawer, and Agent integration tests.
3. **M16-C — Research Task workspace:** task route migration, coordinate-spine stage rail, Plan/Workflow decomposition, indexed Artifacts, claim/evidence connectors, editorial Comparison, quiet Report V3 reading surfaces, and task-flow/reduced-motion tests. It uses A intensity and contains no persistent WebGL.
4. **M16-D — Welcome and completion:** route-split `/welcome` WebGL/Canvas storytelling with semantic/static fallback, shared entry and route motion, responsive/accessibility/performance polish, cross-route visual harmonization, removal of obsolete routes and pathname modes, and full regression.

Each subproject receives its own TDD implementation plan and completion checkpoint. Later subprojects consume the stable interfaces produced by earlier ones; they do not redefine routing, state ownership, or API contracts.

## 14. Testing and Acceptance

### 14.1 Automated checks

- path builder tests cover every canonical route and legacy redirect;
- `getTaskPrimaryRoute` covers every TaskStatus, including replan and report review states;
- typed API tests cover conversation, approval, artifact, version, quality, regeneration, and conflict envelopes;
- component tests cover streaming reconciliation, tool cards, approval cards, stage rail, artifact history, and quality blockers;
- integration tests cover:
  - creating and restoring a conversation;
  - SSE reconnection without duplicate messages;
  - Agent task creation followed by canonical Task navigation;
  - replan/`waiting_user` returning to Plan;
  - targeted artifact regeneration producing a new version;
  - blocked report confirmation;
  - legacy bookmark redirects without loops.

Required final commands:

```powershell
cd apps/web
npm run test
npm run lint
npm run build
```

Tests remain offline and do not call paid models or external research adapters.

### 14.2 Manual acceptance

- direct deep links, refresh, back, and forward work across Agent and Task routes;
- loading, error, empty, streaming, waiting-user, blocked, success, archived, and WebGL fallback states are visible and recoverable;
- mobile, common laptop, and wide-screen layouts handle long goals, repository names, evidence URIs, Markdown, and drawers without overflow;
- keyboard focus, dialog close behavior, status text, reduced motion, and Canvas fallback remain accessible;
- `waiting_user`, pending claims, and weak/missing evidence remain visible;
- the WebGL route does not increase workbench startup bundles or keep rendering after navigation;
- no route uses pathname substring mode detection and no internal navigation uses scattered string URLs.

## 15. Out of Scope

- backend schema, workflow, repository, adapter, or approval redesign;
- a second state management or request library;
- autonomous shell or computer control from Agent chat;
- editing upstream repositories;
- a marketing gate at `/`;
- persistent WebGL behind reading or task work surfaces;
- copying Persona 3 Reload characters, logos, audio, fonts, or proprietary visual assets.

## 16. Approved Decisions Summary

- Foundation-first incremental migration was selected over visual-first or big-bang replacement.
- `/welcome` is an additional B-style product route; `/` still redirects to `/agent/new`.
- The MO brand mark links to `/welcome`.
- Agent uses a two-column default with an on-demand context drawer.
- Task uses a left stage rail and top authoritative status guide.
- `/welcome` uses four-section scroll storytelling.
- Full WebGL is confined to `/welcome`; `/agent/new` uses lightweight Canvas/CSS and unloads entry decoration after conversation starts.
- A governs work surfaces; B governs presentation and short transitions.
