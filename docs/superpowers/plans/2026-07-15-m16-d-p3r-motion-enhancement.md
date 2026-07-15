# M16-D P3R-Inspired Welcome Motion Enhancement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `/welcome` the strongest MO presentation surface by using the six delivered assets in normal desktop mode, adding original angled editorial motion, and retaining the procedural WebGL scene as a lazy depth layer.

**Architecture:** `WelcomeSceneBoundary` mounts one DOM `WelcomeArtworkStage` in every runtime mode and conditionally mounts the existing lazy Canvas above it. A pure presentation model converts authoritative chapter progress into per-plate CSS values; the Canvas becomes transparent and keeps adaptive performance, visibility, reduced-motion, and lifecycle policies.

**Tech Stack:** React 19, TypeScript 6, Three.js 0.185.1, React Three Fiber 9.6.1, Motion 12, Tailwind CSS 4, Vitest, Testing Library, Vite 8.

## Global Constraints

- Use the approved design `docs/superpowers/specs/2026-07-15-m16-d-p3r-motion-enhancement-design.md`.
- Do not add dependencies or change the four approved WebGL dependency versions.
- WebGL remains route-local to `/welcome`; Agent and Task workspaces must have zero Canvas and zero application-owned persistent RAF.
- Mount exactly one raster artwork stage and at most one Canvas.
- Resolve artwork through the existing optional `import.meta.glob`; do not create a Three.js texture loader.
- Keep semantic headings, copy, links, focus, and PRD state meaning in DOM; all artwork is decorative and `aria-hidden`.
- Do not copy P3R characters, logos, typography, audio, icons, illustrations, or exact compositions.
- Reduced motion skips Canvas and all artwork translation, rotation, and clip animation.
- Missing assets and WebGL failure retain a complete CSS/DOM fallback.
- Preserve R-001~R-004, server-state ownership, claim/evidence labels, typed routes, and sanitized Markdown.
- Record the five alpha assets' 1254x1254 resolution shortfall; do not upscale them.
- Preserve the current uncommitted Task 7 accessibility, router, overflow, camera-motion, and next-chapter-anchor work.

**Prepared base:** branch `codex/m16-d-welcome-completion` at `e408420`; Tasks 1-6 are committed and Task 7 hardening is uncommitted.

---

### Task 1: Add a deterministic artwork presentation model

**Files:**
- Create: `apps/web/src/features/welcome/artworkPresentation.ts`
- Test: `apps/web/src/features/welcome/artworkPresentation.test.ts`

**Interfaces:**
- Consumes: `chapterProgress: number`, `activeChapter: 0 | 1 | 2 | 3`, `chapterIndex: 0 | 1 | 2 | 3`, and `reducedMotion: boolean`.
- Produces: `getArtworkPresentation(input): ArtworkPresentation` with opacity, offsets, scale, rotation, clip and active state.

- [ ] **Step 1: Write the failing model tests**

```ts
expect(getArtworkPresentation({
  chapterProgress: 0,
  activeChapter: 0,
  chapterIndex: 0,
  reducedMotion: false,
})).toMatchObject({ active: true, opacity: 0.88, scale: 1.04 })

expect(getArtworkPresentation({
  chapterProgress: 0,
  activeChapter: 0,
  chapterIndex: 1,
  reducedMotion: false,
}).opacity).toBeLessThanOrEqual(0.12)

expect(getArtworkPresentation({
  chapterProgress: Number.NaN,
  activeChapter: 3,
  chapterIndex: 3,
  reducedMotion: true,
})).toEqual({
  active: true,
  opacity: 1,
  xPercent: 0,
  yPercent: 0,
  scale: 1,
  rotationDegrees: 0,
  clipPercent: 0,
})
```

Also assert non-adjacent opacity is zero, all numbers remain finite, progress clamps to 0-1, and odd/even chapters enter from opposing directions.

- [ ] **Step 2: Run the test to verify RED**

Run:

```powershell
cd apps/web
npm.cmd exec vitest run src/features/welcome/artworkPresentation.test.ts
```

Expected: FAIL because `artworkPresentation.ts` does not exist.

- [ ] **Step 3: Implement the pure model**

```ts
import type { WelcomeChapterIndex } from './useWelcomeProgress'

export interface ArtworkPresentation {
  active: boolean
  opacity: number
  xPercent: number
  yPercent: number
  scale: number
  rotationDegrees: number
  clipPercent: number
}

interface ArtworkPresentationInput {
  chapterProgress: number
  activeChapter: WelcomeChapterIndex
  chapterIndex: WelcomeChapterIndex
  reducedMotion: boolean
}

export function getArtworkPresentation(
  input: ArtworkPresentationInput,
): ArtworkPresentation {
  const progress = Number.isFinite(input.chapterProgress)
    ? Math.min(1, Math.max(0, input.chapterProgress))
    : 0
  const distance = input.chapterIndex - input.activeChapter
  const active = distance === 0

  if (input.reducedMotion) {
    return {
      active,
      opacity: active ? 1 : 0,
      xPercent: 0,
      yPercent: 0,
      scale: 1,
      rotationDegrees: 0,
      clipPercent: 0,
    }
  }

  if (Math.abs(distance) > 1) {
    return {
      active: false,
      opacity: 0,
      xPercent: distance * 14,
      yPercent: 0,
      scale: 0.96,
      rotationDegrees: distance * 2,
      clipPercent: 28,
    }
  }

  const localOffset = progress * 3 - input.chapterIndex
  const direction = input.chapterIndex % 2 === 0 ? 1 : -1
  return {
    active,
    opacity: active ? 0.88 : 0.1,
    xPercent: active ? localOffset * -7 : distance * 14,
    yPercent: active ? Math.abs(localOffset) * 2.5 : 1.5,
    scale: active ? 1.04 - Math.min(0.03, Math.abs(localOffset) * 0.02) : 0.96,
    rotationDegrees: active ? direction * 0.8 : distance * 2,
    clipPercent: active ? Math.min(8, Math.abs(localOffset) * 8) : 28,
  }
}
```

- [ ] **Step 4: Run GREEN and focused Welcome tests**

Run:

```powershell
npm.cmd exec vitest run src/features/welcome/artworkPresentation.test.ts src/features/welcome/useWelcomeProgress.test.ts
```

Expected: PASS.

- [ ] **Step 5: Commit the model**

```powershell
git add apps/web/src/features/welcome/artworkPresentation.ts apps/web/src/features/welcome/artworkPresentation.test.ts
git commit -m "feat(web): model Welcome artwork motion"
```

---

### Task 2: Mount delivered artwork in every Welcome runtime mode

**Files:**
- Create: `apps/web/src/features/welcome/WelcomeArtworkStage.tsx`
- Test: `apps/web/src/features/welcome/WelcomeArtworkStage.test.tsx`
- Modify: `apps/web/src/features/welcome/WelcomeSceneBoundary.tsx`
- Modify: `apps/web/src/features/welcome/WelcomeSceneBoundary.test.tsx`
- Modify: `apps/web/src/features/welcome/WelcomeStaticBackdrop.tsx`
- Modify: `apps/web/src/features/welcome/WelcomeStaticBackdrop.test.tsx`

**Interfaces:**
- Consumes: `WelcomeArtwork`, `activeChapter`, `chapterProgress`, `reducedMotion` and Task 1's pure model.
- Produces: one decorative artwork stage shared by normal, pending, rejected and static-only scene paths.

- [ ] **Step 1: Write failing component and boundary tests**

Create fixtures with all six synthetic URLs and assert:

```tsx
render(
  <WelcomeArtworkStage
    artwork={artwork}
    activeChapter={1}
    chapterProgress={0.34}
    reducedMotion={false}
  />,
)

expect(screen.getByTestId('welcome-artwork-stage')).toHaveAttribute(
  'aria-hidden',
  'true',
)
expect(screen.getAllByTestId('welcome-artwork-plate')).toHaveLength(4)
expect(screen.getByTestId('welcome-artwork-plate-active')).toHaveAttribute(
  'src',
  '/evidence.webp',
)
```

Update boundary tests to prove resolved WebGL mode still contains exactly one artwork stage, pending/rejected/static modes contain the same single stage, and `WelcomeStaticBackdrop` no longer renders raster `<img>` elements.

- [ ] **Step 2: Run the tests to verify RED**

Run:

```powershell
npm.cmd exec vitest run src/features/welcome/WelcomeArtworkStage.test.tsx src/features/welcome/WelcomeSceneBoundary.test.tsx src/features/welcome/WelcomeStaticBackdrop.test.tsx
```

Expected: FAIL because `WelcomeArtworkStage` does not exist and normal resolved mode has no raster art.

- [ ] **Step 3: Implement the artwork stage**

Render paper grain, two flat cut fields, four plate wrappers, and fragment mask. Apply presentation values through typed CSS variables:

```tsx
const style = {
  '--mo-art-opacity': presentation.opacity,
  '--mo-art-x': `${presentation.xPercent}%`,
  '--mo-art-y': `${presentation.yPercent}%`,
  '--mo-art-scale': presentation.scale,
  '--mo-art-rotation': `${presentation.rotationDegrees}deg`,
  '--mo-art-clip': `${presentation.clipPercent}%`,
} as CSSProperties
```

Every image uses `alt=""`, `aria-hidden="true"`, `draggable="false"`; the root is `pointer-events-none`.

- [ ] **Step 4: Refactor the scene boundary without duplication**

Extend `WelcomeSceneBoundaryProps` with optional injected `artwork` for tests. Render:

```tsx
<div className="mo-welcome-scene pointer-events-none z-0" aria-hidden="true">
  <WelcomeArtworkStage
    artwork={artwork}
    activeChapter={activeChapter}
    chapterProgress={chapterProgress}
    reducedMotion={staticOnly}
  />
  {staticOnly ? fallback : (
    <WelcomeSceneErrorBoundary fallback={fallback}>
      <Suspense fallback={fallback}>
        <Scene chapterProgress={chapterProgress} />
      </Suspense>
    </WelcomeSceneErrorBoundary>
  )}
</div>
```

Remove raster resolution from `WelcomeStaticBackdrop`; retain its structural lines, test ID and accessibility attributes.

- [ ] **Step 5: Run GREEN and all Welcome component tests**

Run:

```powershell
npm.cmd exec vitest run src/features/welcome
```

Expected: PASS, with normal mode proving the delivered art is present behind Canvas.

- [ ] **Step 6: Commit the shared stage**

```powershell
git add apps/web/src/features/welcome
git commit -m "feat(web): layer Welcome artwork into live scene"
```

---

### Task 3: Add the high-contrast angled composition and stronger depth motion

**Files:**
- Modify: `apps/web/src/index.css`
- Modify: `apps/web/src/features/welcome/scene/WelcomeScene.tsx`
- Modify: `apps/web/src/features/welcome/scene/ResearchGrid.tsx`
- Modify: `apps/web/src/features/welcome/scene/WelcomeCameraRig.tsx`
- Modify: `apps/web/src/features/welcome/scene/cameraModel.ts`
- Modify: `apps/web/src/features/welcome/scene/WelcomeCameraRig.test.ts`
- Modify: `apps/web/src/features/welcome/scene/WelcomeScene.lifecycle.test.tsx`

**Interfaces:**
- Consumes: Task 2 artwork DOM/CSS variables and the existing adaptive runtime policy.
- Produces: flat ink/cobalt cut fields, one-time route reveal, transparent Canvas, stronger chapter reframing and stable reduced-motion poses.

- [ ] **Step 1: Write failing camera and lifecycle assertions**

Add a pure roll contract and transparent-scene assertion:

```ts
expect(getCameraRoll(0, false)).toBeCloseTo(-0.018)
expect(getCameraRoll(1 / 3, false)).toBeGreaterThan(0)
expect(getCameraRoll(0.5, true)).toBe(0)
```

In the lifecycle test, assert the scene no longer mounts an opaque `<color attach="background">`, while hidden-page frameloop, reduced-motion static pose, unmount, and listener cleanup remain unchanged.

- [ ] **Step 2: Run the tests to verify RED**

Run:

```powershell
npm.cmd exec vitest run src/features/welcome/scene/WelcomeCameraRig.test.ts src/features/welcome/scene/WelcomeScene.lifecycle.test.tsx
```

Expected: FAIL because `getCameraRoll` does not exist and the Canvas still owns an opaque color background.

- [ ] **Step 3: Implement camera roll and transparent Canvas**

Add chapter roll poses `[-0.018, 0.024, -0.014, 0.02]`, interpolate them using the same clamped chapter progress as camera position, and return zero for reduced motion. After `camera.lookAt(...)`, damp `camera.rotation.z` toward the roll pose. Remove `<color attach="background" ...>` from `WelcomeScene`.

- [ ] **Step 4: Implement the approved CSS composition**

Add stable classes for:

- `.mo-welcome-artwork-stage`, paper grain and fragment foreground;
- `.mo-welcome-cut-ink` and `.mo-welcome-cut-cobalt` using flat colors and angled polygon clip paths;
- `.mo-welcome-artwork-plate` wrappers driven by Task 1 CSS variables;
- one-time `mo-welcome-cut-enter`, `mo-welcome-plate-reveal` and hero content reveal keyframes;
- z-order: artwork below transparent Canvas, semantic content above both;
- 390/768/1280/1600 crop and reading-zone rules;
- reduced-motion/static selectors that remove transform, rotation, animation and transition.

Replace the old faint `.mo-welcome-art-plate` fallback rules so there is one artwork styling system. Keep the active desktop plate at 0.88 opacity, adjacent traces at 0.1, paper grain at 0.045, and fragment foreground at no more than 0.09.
The route-entry sequence lasts exactly 700 ms and runs once per Welcome mount.

- [ ] **Step 5: Raise WebGL structural contrast without hiding artwork**

Change the grid material opacity from `0.1` to `0.16` and normal particle opacity from `0.26` to `0.32`. Do not change particle counts, DPR caps, performance thresholds or frameloop policy.

- [ ] **Step 6: Run focused tests, typecheck and lint**

Run:

```powershell
npm.cmd exec vitest run src/features/welcome
npm.cmd exec -- tsc -b --pretty false
npm.cmd run lint
```

Expected: PASS with no new warnings.

- [ ] **Step 7: Commit the visual stage**

```powershell
git add apps/web/src/index.css apps/web/src/features/welcome
git commit -m "feat(web): strengthen Welcome editorial motion"
```

---

### Task 4: Re-run M16-D completion, browser QA and documentation gates

**Files:**
- Modify: `docs/context/MO_Frontend.md`
- Modify: `docs/context/MO_DevPlan.md`
- Create: `.superpowers/sdd/task-7-report.md` as a local detailed issue/evidence report; do not stage the QA seed script or `output/`.
- Modify: the existing uncommitted Task 7 files only when a focused regression proves a defect.

**Interfaces:**
- Consumes: completed hybrid Welcome stage and existing M16-D Task 7 hardening.
- Produces: verified milestone evidence, known artwork limitations, final screenshots and completion commit.

- [ ] **Step 1: Run the full frontend gate**

Run from `apps/web`:

```powershell
npm.cmd run test
npm.cmd exec -- tsc -b --pretty false
npm.cmd run lint
npm.cmd run build
```

Expected: all contract/Vitest tests pass; TypeScript and ESLint exit 0; main chunk remains below 500 kB with lazy Welcome/Three chunks and no chunk warning.

- [ ] **Step 2: Run architecture and safety scans**

Run:

```powershell
rg -n "pathname\.includes|getReportViewMode|report/full|report/data|report/evidence|/history" src
rg -n "dangerouslySetInnerHTML" src
rg -n "from ['\"](three|@react-three/fiber|@react-three/drei)" src --glob '!features/welcome/**'
rg -n "PlannedRoutePage|AgentEntryBackdrop|StatusTransition" src
```

Expected: legacy strings only in centralized redirect definitions/tests; no unsafe HTML; WebGL imports only under Welcome; avoided components absent.

- [ ] **Step 3: Perform browser QA without model/network side effects**

Use the existing local preview and deterministic QA API fixture. Inspect 390x844, 768x1024, 1280x800, 1440x900, and 1600x1000. Record:

- one `main`, one Welcome Canvas, zero body/main overflow;
- the active delivered plate is visible in normal WebGL mode;
- CTA and body-copy contrast remain clear;
- Canvas samples are nonblank and change over 250 ms;
- `/welcome -> /agent/new -> back/forward` removes/restores Canvas without residue;
- Agent/Task workspaces contain zero Canvas;
- console has no application errors; retain the fixed-version Three Clock deprecation warning as an upstream limitation only.

Save final desktop/mobile screenshots under `output/playwright/m16-d/` and inspect them with `view_image`.

- [ ] **Step 4: Update context and issue evidence**

Document M16-D as complete in `MO_Frontend.md` and `MO_DevPlan.md` only after gates pass. Record:

- six tracked WebP assets total 478,406 bytes;
- paper grain 1024x1024 opaque;
- four chapter plates plus fragment mask 1254x1254 with real alpha;
- native 2048x2048 shortfall remains for later replacement;
- real browser reduced-motion media emulation and forced WebGL-failure screenshots were unavailable, with component/runtime/CSS coverage retained;
- fixed dependency versions produce one upstream `THREE.Clock` deprecation warning.

- [ ] **Step 5: Run final cleanliness checks**

Run:

```powershell
git diff --check
git status --short
```

Confirm no `.superpowers/sdd/seed_m16_d_qa_task.py`, temporary DB, logs, or `output/` artifact is staged.

- [ ] **Step 6: Commit M16-D completion**

```powershell
git add apps/web/src docs/context/MO_Frontend.md docs/context/MO_DevPlan.md
git commit -m "feat(web): complete M16 dual-workspace rebuild"
```

After the commit, use `verification-before-completion`, `requesting-code-review`, and `finishing-a-development-branch`. Do not merge automatically.
