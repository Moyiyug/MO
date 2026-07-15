# M16-D Welcome, Motion, and Completion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the `/welcome` WebGL product story, lightweight entry-state motion, coherent A/B visual polish, responsive/accessibility hardening, and the final M16 regression and documentation checkpoint.

**Architecture:** `/welcome` owns a lazy React Three Fiber scene with DOM-first content and static fallback. Workbench routes receive only CSS/Motion transitions and never import the WebGL bundle. Performance, visibility, and reduced-motion policies are explicit pure functions with tests.

**Tech Stack:** React 19, TypeScript 6, Three.js `0.185.1`, `@react-three/fiber` `9.6.1`, `@react-three/drei` `10.7.7`, `@types/three` `0.185.1`, Motion 12, Tailwind CSS 4, Vitest, Testing Library.

**Prepared Base:** `codex/m16-d-welcome-completion` at `d47f5b1`, the completed M16-C checkpoint.

**Artwork Contracts:** `docs/superpowers/specs/2026-07-15-m16-d-art-asset-brief.md` and `docs/superpowers/specs/2026-07-15-m16-d-image2-prompts.md`.

## Global Constraints

- Requires completed M16-A, M16-B, and M16-C checkpoints.
- Full WebGL is allowed only on `/welcome`.
- `/agent/new` already uses the lightweight SVG/CSS `AgentAtlasField`; do not add a second Canvas, RAF loop, or entry backdrop.
- DOM headings, links, and calls to action remain complete without WebGL.
- No Persona character, logo, font, audio, model, texture, or proprietary visual asset is copied.
- Dependency installation is an R-004 action and requires explicit approval before execution.
- `prefers-reduced-motion`, low performance, background tabs, and WebGL failure have deterministic fallbacks.
- Existing `useMotionSafe`, `BlueprintPanel`, `OrnamentLayer`, route-lazy modules, and backend-bound workflow motion are reused instead of duplicated.
- The four chapter plates are static/reduced-motion fallback decoration only; the WebGL scene remains procedural and does not wait on an asset loader.
- Reserved artwork is optional during Tasks 1-6. Missing files select the CSS/procedural fallback and never fail TypeScript, tests, or Vite; all six files become mandatory only at the final M16-D visual gate.

## Preparation Audit - 2026-07-15

- M16-C is complete on the selected base: canonical thin routes, route-level lazy loading, ResearchArtifacts/Evidence/Comparison/Report V3, Settings, legacy redirects, and obsolete task page cleanup are present.
- Fresh baseline on the same `d47f5b1` commit: 62 contract tests + 343 Vitest tests passed (405 total), TypeScript passed, ESLint passed, and Vite transformed 2826 modules with a 462.44 kB main chunk and no 500 kB warning.
- `PlannedRoutePage` now serves only `/welcome` plus one migration-state test. Task 1 replaces that route and removes the obsolete component/test case.
- `StepNode` already derives draw/pulse/settle decoration from authoritative `displayStatus`; Task 5 must test and preserve that behavior rather than introduce a parallel status animation component.
- The M16-D worktree intentionally has no `node_modules`. No install has run. Task 1 remains blocked on explicit R-004 dependency approval.
- Current package metadata was checked without installation: Fiber `9.6.1` supports React `>=19 <19.3` and Three `>=0.156`; Drei `10.7.7` supports React 19, Fiber 9, and Three `>=0.159`.

---

### Task 1: Add approved WebGL dependencies and a lazy boundary

**Files:**
- Modify: `apps/web/package.json`
- Create: `apps/web/src/features/welcome/WelcomeView.tsx`
- Create: `apps/web/src/features/welcome/WelcomeSceneBoundary.tsx`
- Create: `apps/web/src/features/welcome/WelcomeStaticBackdrop.tsx`
- Create: `apps/web/src/app/routes/WelcomeRoute.tsx`
- Test: `apps/web/src/features/welcome/WelcomeSceneBoundary.test.tsx`
- Test: `apps/web/src/app/router.test.tsx`
- Modify: `apps/web/src/app/layouts/GlobalShell.test.tsx`
- Modify: `apps/web/src/app/router.tsx`
- Delete: `apps/web/src/app/routes/PlannedRoutePage.tsx`

**Interfaces:**
- Produces: DOM-first Welcome route, lazy `WelcomeScene`, caught WebGL failure, static fallback, and no WebGL import from workbench modules.

- [ ] **Step 1: Obtain the WebGL dependency approval**

Record explicit approval for installing the exact versions `three@0.185.1`, `@react-three/fiber@9.6.1`, `@react-three/drei@10.7.7`, and dev dependency `@types/three@0.185.1`. Do not run either install command before approval.

- [ ] **Step 2: Install approved dependencies**

Run:

```powershell
cd apps/web
npm.cmd install --save-exact three@0.185.1 @react-three/fiber@9.6.1 @react-three/drei@10.7.7
npm.cmd install --save-dev --save-exact @types/three@0.185.1
```

Expected: production dependencies and lockfile update; React remains major version 19.

- [ ] **Step 3: Write failing boundary tests**

Mock the lazy scene to resolve, reject, and remain pending. Assert DOM heading/CTAs always render, rejection shows `WelcomeStaticBackdrop`, and the fallback has no inaccessible canvas-only content. Add a router assertion that `/welcome` uses a lazy route module and no longer renders `PlannedRoutePage`.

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

Mount the route with the existing router-lazy convention:

```tsx
const lazyWelcomeRoute = async () => ({
  Component: (await import('./routes/WelcomeRoute')).WelcomeRoute,
})

// child route
{ path: 'welcome', lazy: lazyWelcomeRoute }
```

Remove `PlannedRoutePage` and its migration-only test after `/welcome` is real. Do not change the `/` redirect to `/agent/new`.

- [ ] **Step 6: Mount and verify**

Run: `npm.cmd exec vitest run src/features/welcome/WelcomeSceneBoundary.test.tsx`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add apps/web/package.json apps/web/package-lock.json apps/web/src/features/welcome apps/web/src/app/routes/WelcomeRoute.tsx apps/web/src/app/router.tsx apps/web/src/app/router.test.tsx apps/web/src/app/layouts/GlobalShell.test.tsx
git add -u apps/web/src/app/routes/PlannedRoutePage.tsx
git commit -m "feat(web): add lazy Welcome WebGL boundary"
```

---

### Task 2: Implement tested performance and motion policies

**Files:**
- Create: `apps/web/src/features/welcome/scene/performancePolicy.ts`
- Test: `apps/web/src/features/welcome/scene/performancePolicy.test.ts`
- Create: `apps/web/src/features/welcome/hooks/usePageVisibility.ts`
- Create: `apps/web/src/features/welcome/hooks/useWelcomeRuntimePolicy.ts`
- Test: `apps/web/src/features/welcome/hooks/useWelcomeRuntimePolicy.test.ts`

**Interfaces:**
- Consumes: the established Motion `useReducedMotion` preference semantics used by `components/common/visual/useMotionSafe.ts`.
- Produces: `getSceneQuality(input): SceneQuality` plus one Welcome-local runtime policy for visibility, reduced motion, and adaptive performance.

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

`usePageVisibility` subscribes to `visibilitychange`. `useWelcomeRuntimePolicy` combines it with Motion's `useReducedMotion` and the Drei performance factor. Do not create a second global preference store or another generic reduced-motion hook.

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
- Create: `apps/web/src/features/welcome/scene/ProblemField.tsx`
- Create: `apps/web/src/features/welcome/scene/EvidenceTrace.tsx`
- Create: `apps/web/src/features/welcome/scene/ControlledExecution.tsx`
- Create: `apps/web/src/features/welcome/scene/VersionedConclusion.tsx`
- Create: `apps/web/src/features/welcome/scene/sceneModel.ts`
- Test: `apps/web/src/features/welcome/scene/sceneModel.test.ts`

**Interfaces:**
- Produces: deterministic procedural scene data from a fixed seed and `chapterProgress: number` input; no external asset loader.

- [ ] **Step 1: Write failing deterministic-model tests**

Assert the same seed yields identical nodes/edges; facts, inferences, recommendations, pending claims, approvals, checkpoints, and snapshots have distinct shape IDs; all edge endpoints exist; and mobile quality respects particle/node caps.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/features/welcome/scene/sceneModel.test.ts`

Expected: FAIL.

- [ ] **Step 3: Implement procedural scene data**

```ts
export interface SceneNode {
  id: string
  kind: 'question' | 'fact' | 'inference' | 'recommendation' | 'pending' | 'approval' | 'checkpoint' | 'snapshot' | 'decision'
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

`WelcomeScene` mounts `<Canvas frameloop={visible ? 'always' : 'never'}>` with bounded DPR. Use instanced geometry/segments for nodes and connections. Each chapter component reads normalized chapter progress and changes opacity/position without allocating geometry per frame. The scene does not import the static chapter plates or start an external texture loader.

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
- Create: `apps/web/src/features/welcome/welcomeArtwork.ts`
- Test: `apps/web/src/features/welcome/welcomeAssets.test.ts`
- Consume when delivered: the six reserved asset base names and accepted extensions listed in `apps/web/src/features/welcome/assets/README.md`
- Modify: `apps/web/src/features/welcome/WelcomeView.tsx`
- Modify: `apps/web/src/features/welcome/WelcomeStaticBackdrop.tsx`
- Modify: `apps/web/src/index.css`

**Interfaces:**
- Consumes: optional files named by `docs/superpowers/specs/2026-07-15-m16-d-art-asset-brief.md`; absence is a supported state until final visual QA.
- Produces: normalized chapter progress, active chapter index, angled DOM masks, stable CTAs, optional art-backed static fallback, and reduced-motion chapter behavior.

- [ ] **Step 1: Write failing progress tests**

Assert scroll ratios map to four chapter intervals, values clamp to 0–1, active chapter changes at explicit boundaries, and reduced motion returns discrete chapter values. In `welcomeAssets.test.ts`, assert the six reserved names are exact, an empty module map returns `null` for every optional asset, injected module URLs map to the correct chapter, and the artwork manifest contains no semantic copy.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/features/welcome/useWelcomeProgress.test.ts`

Expected: FAIL.

- [ ] **Step 3: Implement progress mapping**

Use a pure `mapWelcomeProgress(scrollRatio, reducedMotion)` function and a hook that observes the Welcome container. Do not read global scroll in render.

- [ ] **Step 4: Implement four semantic sections**

Each section contains an `h2`, concise Chinese explanation, and hidden-on-small-screen supporting label. DOM layers use angled clip paths and 60–90 ms stagger only when reduced motion is false. The final CTAs remain keyboard reachable and visible above Canvas.

`welcomeArtwork.ts` uses a route-local `import.meta.glob('./assets/*.{webp,png,jpg,jpeg}', { eager: true, query: '?url', import: 'default' })` map rather than direct imports. Select by reserved base name with deterministic priority WebP, then PNG, then JPEG. Ignore every `-key.png` source. Missing names return `null`; no request is made for an absent file. `WelcomeStaticBackdrop` renders available URLs as decorative images with empty alt text and `aria-hidden`, otherwise it renders the CSS/procedural fallback. Headings, explanations, chapter order, and CTAs remain complete when images are absent or disabled. Use the paper grain and fragment mask only at low opacity and never behind body copy at contrast-reducing strength.

- [ ] **Step 5: Verify and commit**

Run: `npm.cmd exec vitest run src/features/welcome`

Expected: PASS.

```powershell
git add apps/web/src/features/welcome apps/web/src/index.css
git commit -m "feat(web): add Welcome scroll narrative"
```

---

### Task 5: Consolidate route motion without duplicating workspace animation

**Files:**
- Create: `apps/web/src/components/common/motion/RouteTransition.tsx`
- Test: `apps/web/src/components/common/motion/RouteTransition.test.tsx`
- Create: `apps/web/src/components/common/motion/motionArchitecture.test.ts`
- Modify: `apps/web/src/app/layouts/GlobalShell.tsx`
- Modify: `apps/web/src/app/layouts/GlobalShell.test.tsx`
- Modify: `apps/web/src/index.css`

**Interfaces:**
- Consumes: `useMotionSafe`, the existing SVG/CSS `AgentAtlasField`, and `StepNode.displayStatus` backed by task query/SSE reconciliation.
- Produces: a 160-220 ms outlet-only route transition and static guards against WebGL/RAF duplication in Agent/Task workspaces.

- [ ] **Step 1: Write failing route-motion and architecture tests**

Assert reduced motion removes translation, the shell/header stays mounted while only the outlet changes, and route identity uses `location.key` rather than pathname-based page mode branching. The architecture test scans production modules and asserts:

- no `Canvas`, Three import, or persistent `requestAnimationFrame` exists under Agent or Task features;
- `AgentNewView` continues to use `AgentAtlasField` and does not add `AgentEntryBackdrop`;
- `StepNode` continues to derive draw/pulse/settle decoration from `displayStatus` and introduces no parallel optimistic status store.

- [ ] **Step 2: Verify failure**

Run: `npm.cmd exec vitest run src/components/common/motion/RouteTransition.test.tsx src/components/common/motion/motionArchitecture.test.ts`

Expected: FAIL because `RouteTransition` does not exist.

- [ ] **Step 3: Implement the route transition**

Use the existing `motion` dependency and the established `useMotionSafe` preference. `RouteTransition` accepts the React Router `location.key`, keeps `GlobalShell` fixed, and transitions only outlet content. It must not inspect `location.pathname` or select page modes.

- [ ] **Step 4: Preserve existing workspace motion**

Do not create `StatusTransition`, `AgentEntryBackdrop`, or another reduced-motion store. Audit the existing Agent entry and workflow status effects; change them only if the new tests expose an actual accessibility or lifecycle defect.

- [ ] **Step 5: Verify and commit**

Run: `npm.cmd exec vitest run src/components/common/motion src/app/layouts/GlobalShell.test.tsx src/features/agent src/features/workflow`

Expected: PASS.

```powershell
git add apps/web/src/components/common/motion apps/web/src/app/layouts/GlobalShell.tsx apps/web/src/app/layouts/GlobalShell.test.tsx apps/web/src/index.css
git commit -m "feat(web): unify M16 route motion"
```

---

### Task 6: Responsive, accessibility, and bundle hardening

**Files:**
- Create: `apps/web/src/app/accessibility.test.tsx`
- Create: `apps/web/src/features/welcome/welcomeBundleBoundary.test.ts`
- Create: `apps/web/src/features/welcome/scene/WelcomeScene.lifecycle.test.tsx`
- Modify: responsive styles/components identified by tests under `apps/web/src/app/layouts/` and `apps/web/src/features/`
- Modify: `apps/web/vite.config.ts` only if deterministic chunk naming is required for bundle assertions

- [ ] **Step 1: Write failing accessibility tests**

Assert skip link, landmark labels, drawer focus/close behavior, approval names, reduced-motion classes, non-color status text, and DOM Welcome CTAs without Canvas.

- [ ] **Step 2: Write failing bundle-boundary test**

Read the module graph source and assert no module under `app/layouts`, `features/agent`, `features/tasks`, `features/report`, or `features/research-artifacts` imports `three`, `@react-three/fiber`, or Welcome scene modules. Add lifecycle tests proving hidden documents select `frameloop="never"`, reduced motion selects static chapter poses, and unmount releases the scene without a residual RAF or event listener.

- [ ] **Step 3: Verify failure**

Run: `npm.cmd exec vitest run src/app/accessibility.test.tsx src/features/welcome/welcomeBundleBoundary.test.ts src/features/welcome/scene/WelcomeScene.lifecycle.test.tsx`

Expected: FAIL until all labels/focus/boundaries are complete.

- [ ] **Step 4: Fix responsive and accessibility failures**

Validate 390 px, 768 px, 1280 px, and 1600 px layouts. Drawers overlay rather than shrink timelines/readers on narrow widths. Long goals, repository names, evidence URIs, and Markdown use wrapping/overflow containment. Canvas remains `aria-hidden`.

- [ ] **Step 5: Verify production chunk isolation**

Run: `npm.cmd run build`

Expected: Vite output contains lazy Welcome and Three vendor chunks; the workbench main chunk remains below 500 kB raw and does not eagerly reference the Three vendor chunk. Split the Welcome vendor only if the default chunk exceeds the warning threshold; do not weaken the global warning limit.

- [ ] **Step 6: Run focused tests and commit**

```powershell
npm.cmd exec vitest run src/app/accessibility.test.tsx src/features/welcome/welcomeBundleBoundary.test.ts src/features/welcome/scene/WelcomeScene.lifecycle.test.tsx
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
npm.cmd exec -- tsc -b --pretty false
npm.cmd run lint
npm.cmd run build
```

Expected: PASS with exact counts recorded.

- [ ] **Step 2: Run static architecture checks**

```powershell
rg -n "pathname\.includes|getReportViewMode|report/full|report/data|report/evidence|/history" src
rg -n "dangerouslySetInnerHTML" src
rg -n "from ['\"](three|@react-three/fiber|@react-three/drei)" src --glob '!features/welcome/**'
rg -n "PlannedRoutePage|AgentEntryBackdrop|StatusTransition" src
```

Expected: legacy route strings only in centralized redirect definitions/tests; no unsafe HTML; WebGL imports only under Welcome; removed/avoided duplicate components have no matches.

- [ ] **Step 3: Perform browser QA with local mock/demo data**

Verify `/welcome`, `/agent/new`, restored conversation, `/tasks`, Task Plan/Workflow/Artifacts/Evidence/Comparison/Report, and report section routes at 1440 x 900 and 390 x 844. Confirm refresh/back/forward, loading/error/empty/waiting-user, the six delivered static assets, WebGL failure fallback, and reduced motion.

For `/welcome`, save desktop/mobile screenshots and run canvas-pixel checks after two animation frames: the canvas bounds are non-zero, sampled pixels contain non-background variance, the scene changes between two normal-motion samples, and reduced motion produces a stable nonblank frame. Navigate away and confirm the Welcome canvas is removed and no Welcome RAF continues. Inspect the screenshots with `view_image` before accepting framing or crop safety.

Do not run a live model, paid API, repository clone, dependency install, or task shell as part of visual QA.

- [ ] **Step 4: Remove proven-dead assets and code**

Use `rg` to prove each candidate unused. Delete only obsolete frontend files/assets created by the old implementation; preserve centralized legacy redirects, user files, and unrelated runtime artifacts.

- [ ] **Step 5: Update documentation**

Before marking M16 complete, verify all six reserved base names are present in an accepted extension, four chapter plates plus the mask have alpha, no `-key.png` source is shipped, the paper grain is opaque, every image has the specified dimensions, individual byte budgets pass after optimization, and the combined size is <= 1.8 MB. Then document canonical routes, A/B visual allocation, WebGL fallback/performance policy, state ownership, and exact verification evidence.

- [ ] **Step 6: Commit**

```powershell
git add apps/web docs/context README.md
git commit -m "feat(web): complete M16 dual-workspace rebuild"
```

## M16-D and Milestone Completion Gate

- `/welcome` delivers the approved four-chapter WebGL story with DOM-first fallback.
- All six reserved Image2 assets pass filename, alpha, dimension, content, crop, and byte-budget checks.
- WebGL is lazy, adaptive, pausable, reduced-motion safe, and absent from workbench imports.
- Agent and Task workbenches retain A-style readability and authoritative backend state.
- All canonical and legacy routes behave as specified.
- Tests, lint, build, responsive QA, accessibility QA, and offline demo navigation pass.
- Context documents contain exact evidence before M16 is marked complete.
