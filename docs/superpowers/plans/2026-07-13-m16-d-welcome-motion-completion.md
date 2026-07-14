# M16-D Welcome, Motion, and Completion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the `/welcome` WebGL product story, lightweight entry-state motion, coherent A/B visual polish, responsive/accessibility hardening, and the final M16 regression and documentation checkpoint.

**Architecture:** `/welcome` owns a lazy React Three Fiber scene with DOM-first content and static fallback. Workbench routes receive only CSS/Motion transitions and never import the WebGL bundle. Performance, visibility, and reduced-motion policies are explicit pure functions with tests.

**Tech Stack:** React 19, TypeScript 6, Three.js, `@react-three/fiber` v9, `@react-three/drei`, Motion 12, Tailwind CSS 4, Vitest, Testing Library.

## Global Constraints

- Requires completed M16-A, M16-B, and M16-C checkpoints.
- Full WebGL is allowed only on `/welcome`.
- `/agent/new` uses lightweight Canvas/CSS and unloads entry decoration after conversation creation.
- DOM headings, links, and calls to action remain complete without WebGL.
- No Persona character, logo, font, audio, model, texture, or proprietary visual asset is copied.
- Dependency installation is an R-004 action and requires explicit approval before execution.
- `prefers-reduced-motion`, low performance, background tabs, and WebGL failure have deterministic fallbacks.

---

### Task 1: Add approved WebGL dependencies and a lazy boundary

**Files:**
- Modify: `apps/web/package.json`
- Create: `apps/web/src/features/welcome/WelcomeView.tsx`
- Create: `apps/web/src/features/welcome/WelcomeSceneBoundary.tsx`
- Create: `apps/web/src/features/welcome/WelcomeStaticBackdrop.tsx`
- Create: `apps/web/src/app/routes/WelcomeRoute.tsx`
- Test: `apps/web/src/features/welcome/WelcomeSceneBoundary.test.tsx`
- Modify: `apps/web/src/app/router.tsx`

**Interfaces:**
- Produces: DOM-first Welcome route, lazy `WelcomeScene`, caught WebGL failure, static fallback, and no WebGL import from workbench modules.

- [ ] **Step 1: Obtain the WebGL dependency approval**

Record explicit approval for installing `three`, `@react-three/fiber@9`, and `@react-three/drei`. Do not run the install command before approval.

- [ ] **Step 2: Install approved dependencies**

Run:

```powershell
cd apps/web
npm.cmd install three @react-three/fiber@9 @react-three/drei
```

Expected: production dependencies and lockfile update; React remains major version 19.

- [ ] **Step 3: Write failing boundary tests**

Mock the lazy scene to resolve, reject, and remain pending. Assert DOM heading/CTAs always render, rejection shows `WelcomeStaticBackdrop`, and the fallback has no inaccessible canvas-only content.

- [ ] **Step 4: Verify failure**

Run: `npm.cmd exec vitest run src/features/welcome/WelcomeSceneBoundary.test.tsx`

Expected: FAIL.

- [ ] **Step 5: Implement the DOM-first lazy boundary**

```tsx
const WelcomeScene = lazy(() => import('./scene/WelcomeScene'))

export function WelcomeSceneBoundary() {
  return (
    <WelcomeSceneErrorBoundary fallback={<WelcomeStaticBackdrop />}>
      <Suspense fallback={<WelcomeStaticBackdrop />}>
        <WelcomeScene />
      </Suspense>
    </WelcomeSceneErrorBoundary>
  )
}
```

`WelcomeView` renders four semantic sections and two DOM links using `routePaths.agent.new()` and `routePaths.tasks.new()` above the background layer.

- [ ] **Step 6: Mount and verify**

Run: `npm.cmd exec vitest run src/features/welcome/WelcomeSceneBoundary.test.tsx`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add apps/web/package.json apps/web/package-lock.json apps/web/src/features/welcome apps/web/src/app/routes/WelcomeRoute.tsx apps/web/src/app/router.tsx
git commit -m "feat(web): add lazy Welcome WebGL boundary"
```

---

### Task 2: Implement tested performance and motion policies

**Files:**
- Create: `apps/web/src/features/welcome/scene/performancePolicy.ts`
- Test: `apps/web/src/features/welcome/scene/performancePolicy.test.ts`
- Create: `apps/web/src/features/welcome/hooks/usePageVisibility.ts`
- Create: `apps/web/src/features/welcome/hooks/useReducedMotionPreference.ts`
- Test: `apps/web/src/features/welcome/hooks/useReducedMotionPreference.test.ts`

**Interfaces:**
- Produces: `getSceneQuality(input): SceneQuality`, visibility pause state, and reduced-motion state.

- [ ] **Step 1: Write failing policy tests**

```ts
expect(getSceneQuality({ width: 390, dpr: 3, reducedMotion: false, performanceFactor: .4 }))
  .toEqual({ dpr: 1, particles: 180, depthLayers: 2, postprocessing: false })
expect(getSceneQuality({ width: 1440, dpr: 2, reducedMotion: true, performanceFactor: 1 }))
  .toMatchObject({ particles: 0, depthLayers: 1, postprocessing: false })
```

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/features/welcome/scene/performancePolicy.test.ts`

Expected: FAIL.

- [ ] **Step 3: Implement the pure policy**

Define exact desktop/tablet/mobile thresholds, clamp DPR to 1–1.75, cap particles at 900 desktop/360 tablet/180 mobile, disable postprocessing below performance factor 0.65, and force static quality under reduced motion.

- [ ] **Step 4: Implement browser hooks**

`usePageVisibility` subscribes to `visibilitychange`; `useReducedMotionPreference` subscribes to `matchMedia('(prefers-reduced-motion: reduce)')` and cleans up listeners.

- [ ] **Step 5: Verify policies**

Run: `npm.cmd exec vitest run src/features/welcome/scene/performancePolicy.test.ts src/features/welcome/hooks`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add apps/web/src/features/welcome/scene/performancePolicy.ts apps/web/src/features/welcome/scene/performancePolicy.test.ts apps/web/src/features/welcome/hooks
git commit -m "feat(web): add adaptive Welcome scene policy"
```

---

### Task 3: Build the four-chapter procedural WebGL scene

**Files:**
- Create: `apps/web/src/features/welcome/scene/WelcomeScene.tsx`
- Create: `apps/web/src/features/welcome/scene/WelcomeCameraRig.tsx`
- Create: `apps/web/src/features/welcome/scene/ResearchGrid.tsx`
- Create: `apps/web/src/features/welcome/scene/QuestionField.tsx`
- Create: `apps/web/src/features/welcome/scene/PlanStructure.tsx`
- Create: `apps/web/src/features/welcome/scene/EvidenceNetwork.tsx`
- Create: `apps/web/src/features/welcome/scene/DecisionBlueprint.tsx`
- Create: `apps/web/src/features/welcome/scene/sceneModel.ts`
- Test: `apps/web/src/features/welcome/scene/sceneModel.test.ts`

**Interfaces:**
- Produces: deterministic procedural scene data from a fixed seed and `chapterProgress: number` input; no external asset loader.

- [ ] **Step 1: Write failing deterministic-model tests**

Assert the same seed yields identical nodes/edges, facts/inferences/recommendations/pending have distinct shape IDs, all edge endpoints exist, and mobile quality respects particle/node caps.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/features/welcome/scene/sceneModel.test.ts`

Expected: FAIL.

- [ ] **Step 3: Implement procedural scene data**

```ts
export interface SceneNode {
  id: string
  kind: 'question' | 'plan' | 'fact' | 'inference' | 'recommendation' | 'pending' | 'decision'
  position: readonly [number, number, number]
  scale: number
}
export interface SceneEdge { from: string; to: string; strength: number }
export function createSceneModel(seed: number, quality: SceneQuality): {
  nodes: SceneNode[]; edges: SceneEdge[]; particles: Float32Array
}
```

Use an internal seeded PRNG; do not use `Math.random()` during render.

- [ ] **Step 4: Implement scene components**

`WelcomeScene` mounts `<Canvas frameloop={visible ? 'always' : 'never'}>` with bounded DPR. Use instanced geometry/segments for nodes and connections. Each chapter component reads normalized chapter progress and changes opacity/position without allocating geometry per frame.

- [ ] **Step 5: Implement camera progression**

`WelcomeCameraRig` interpolates through four fixed camera poses. Reduced motion selects the current pose without interpolation. Camera controls are not user-draggable; scroll remains the only narrative driver.

- [ ] **Step 6: Verify tests and build**

Run:

```powershell
npm.cmd exec vitest run src/features/welcome/scene/sceneModel.test.ts
npm.cmd exec tsc -b --pretty false
```

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add apps/web/src/features/welcome/scene
git commit -m "feat(web): build procedural Welcome research scene"
```

---

### Task 4: Connect scroll chapters and accessible DOM narrative

**Files:**
- Create: `apps/web/src/features/welcome/WelcomeChapters.tsx`
- Create: `apps/web/src/features/welcome/useWelcomeProgress.ts`
- Test: `apps/web/src/features/welcome/useWelcomeProgress.test.ts`
- Modify: `apps/web/src/features/welcome/WelcomeView.tsx`
- Modify: `apps/web/src/index.css`

**Interfaces:**
- Produces: normalized chapter progress, active chapter index, angled DOM masks, stable CTAs, and reduced-motion chapter behavior.

- [ ] **Step 1: Write failing progress tests**

Assert scroll ratios map to four chapter intervals, values clamp to 0–1, active chapter changes at explicit boundaries, and reduced motion returns discrete chapter values.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/features/welcome/useWelcomeProgress.test.ts`

Expected: FAIL.

- [ ] **Step 3: Implement progress mapping**

Use a pure `mapWelcomeProgress(scrollRatio, reducedMotion)` function and a hook that observes the Welcome container. Do not read global scroll in render.

- [ ] **Step 4: Implement four semantic sections**

Each section contains an `h2`, concise Chinese explanation, and hidden-on-small-screen supporting label. DOM layers use angled clip paths and 60–90 ms stagger only when reduced motion is false. The final CTAs remain keyboard reachable and visible above Canvas.

- [ ] **Step 5: Verify and commit**

Run: `npm.cmd exec vitest run src/features/welcome`

Expected: PASS.

```powershell
git add apps/web/src/features/welcome apps/web/src/index.css
git commit -m "feat(web): add Welcome scroll narrative"
```

---

### Task 5: Add lightweight Agent entry motion and workbench transitions

**Files:**
- Create: `apps/web/src/components/common/motion/RouteTransition.tsx`
- Create: `apps/web/src/components/common/motion/StatusTransition.tsx`
- Create: `apps/web/src/features/agent/components/AgentEntryBackdrop.tsx`
- Test: `apps/web/src/components/common/motion/StatusTransition.test.tsx`
- Modify: `apps/web/src/features/agent/AgentNewView.tsx`
- Modify: `apps/web/src/app/layouts/GlobalShell.tsx`
- Modify: `apps/web/src/features/workflow/StepNode.tsx`
- Modify: `apps/web/src/index.css`

**Interfaces:**
- Produces: 160–220 ms route transitions, one-shot status pulses, lightweight Agent entry decoration, and authoritative workflow animations.

- [ ] **Step 1: Write failing motion tests**

Assert reduced motion removes translation, `waiting_user` pulses once, repeated identical status does not replay, and Agent entry backdrop unmounts when a conversation ID exists.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/components/common/motion/StatusTransition.test.tsx`

Expected: FAIL.

- [ ] **Step 3: Implement motion primitives**

Use existing `motion` dependency. RouteTransition keeps GlobalShell fixed and transitions only the outlet. StatusTransition keys animation by `(entityId, status, seq)` so stale rerenders do not replay.

- [ ] **Step 4: Implement Agent entry decoration**

Use a 2D canvas or CSS layers with bounded RAF and `visibilitychange` pause. The backdrop is decorative, pointer-inert, and unmounted after new-conversation navigation.

- [ ] **Step 5: Bind workflow animation to backend state**

Running edges animate only when the corresponding SSE-derived state is `running`; waiting-user pulses once; completed/failed states stop animation.

- [ ] **Step 6: Verify and commit**

Run: `npm.cmd exec vitest run src/components/common/motion src/features/agent`

Expected: PASS.

```powershell
git add apps/web/src/components/common/motion apps/web/src/features/agent/components/AgentEntryBackdrop.tsx apps/web/src/features/agent/AgentNewView.tsx apps/web/src/app/layouts/GlobalShell.tsx apps/web/src/features/workflow/StepNode.tsx apps/web/src/index.css
git commit -m "feat(web): add guided M16 motion system"
```

---

### Task 6: Responsive, accessibility, and bundle hardening

**Files:**
- Create: `apps/web/src/app/accessibility.test.tsx`
- Create: `apps/web/src/features/welcome/welcomeBundleBoundary.test.ts`
- Modify: responsive styles/components identified by tests under `apps/web/src/app/layouts/` and `apps/web/src/features/`
- Modify: `apps/web/vite.config.ts` only if deterministic chunk naming is required for bundle assertions

- [ ] **Step 1: Write failing accessibility tests**

Assert skip link, landmark labels, drawer focus/close behavior, approval names, reduced-motion classes, non-color status text, and DOM Welcome CTAs without Canvas.

- [ ] **Step 2: Write failing bundle-boundary test**

Read the module graph source and assert no module under `app/layouts`, `features/agent`, `features/tasks`, `features/report`, or `features/research-artifacts` imports `three`, `@react-three/fiber`, or Welcome scene modules.

- [ ] **Step 3: Verify failure**

Run: `npm.cmd exec vitest run src/app/accessibility.test.tsx src/features/welcome/welcomeBundleBoundary.test.ts`

Expected: FAIL until all labels/focus/boundaries are complete.

- [ ] **Step 4: Fix responsive and accessibility failures**

Validate 390 px, 768 px, 1280 px, and 1600 px layouts. Drawers overlay rather than shrink timelines/readers on narrow widths. Long goals, repository names, evidence URIs, and Markdown use wrapping/overflow containment. Canvas remains `aria-hidden`.

- [ ] **Step 5: Verify production chunk isolation**

Run: `npm.cmd run build`

Expected: Vite output contains a lazy Welcome/Three chunk; primary workbench entry chunks do not eagerly include it.

- [ ] **Step 6: Run focused tests and commit**

```powershell
npm.cmd exec vitest run src/app/accessibility.test.tsx src/features/welcome/welcomeBundleBoundary.test.ts
git add apps/web/src apps/web/vite.config.ts
git commit -m "fix(web): harden M16 accessibility and responsive layout"
```

---

### Task 7: Final M16 visual QA, cleanup, and documentation

**Files:**
- Modify: `docs/context/MO_Frontend.md`
- Modify: `docs/context/MO_Tech.md`
- Modify: `docs/context/MO_DevPlan.md`
- Modify: `README.md` only if routes or startup guidance are documented there

- [ ] **Step 1: Run the full frontend gate**

```powershell
cd apps/web
npm.cmd run test
npm.cmd run lint
npm.cmd run build
```

Expected: PASS with exact counts recorded.

- [ ] **Step 2: Run static architecture checks**

```powershell
rg -n "pathname\.includes|getReportViewMode|report/full|report/data|report/evidence|/history" src
rg -n "dangerouslySetInnerHTML" src
rg -n "from ['\"](three|@react-three/fiber|@react-three/drei)" src --glob '!features/welcome/**'
```

Expected: legacy route strings only in redirect definitions; no unsafe HTML; WebGL imports only under Welcome.

- [ ] **Step 3: Perform browser QA with local mock/demo data**

Verify `/welcome`, `/agent/new`, restored conversation, `/tasks`, Task Plan/Workflow/Artifacts/Evidence/Comparison/Report, and report section routes at desktop and mobile widths. Confirm refresh/back/forward, loading/error/empty/waiting-user, static WebGL fallback, and reduced motion.

Do not run a live model, paid API, repository clone, dependency install, or task shell as part of visual QA.

- [ ] **Step 4: Remove proven-dead assets and code**

Use `rg` to prove each candidate unused. Delete only obsolete frontend files/assets created by the old implementation; preserve user files and unrelated runtime artifacts.

- [ ] **Step 5: Update documentation**

Mark M16 complete only after the full gate and browser QA pass. Document canonical routes, A/B visual allocation, WebGL fallback/performance policy, state ownership, and exact verification evidence.

- [ ] **Step 6: Commit**

```powershell
git add apps/web docs/context README.md
git commit -m "feat(web): complete M16 dual-workspace rebuild"
```

## M16-D and Milestone Completion Gate

- `/welcome` delivers the approved four-chapter WebGL story with DOM-first fallback.
- WebGL is lazy, adaptive, pausable, reduced-motion safe, and absent from workbench imports.
- Agent and Task workbenches retain A-style readability and authoritative backend state.
- All canonical and legacy routes behave as specified.
- Tests, lint, build, responsive QA, accessibility QA, and offline demo navigation pass.
- Context documents contain exact evidence before M16 is marked complete.
