# M16-D P3R-Inspired Welcome Motion Enhancement Design

**Date:** 2026-07-15

**Status:** Approved direction A

**Scope:** `/welcome` visual stage only

**Related requirements:** P-001~P-011, F-010, F-016~F-020, R-001~R-004

## 1. Objective

Make `/welcome` the strongest B-intensity surface in MO and visibly more expressive than `/agent/new`. The current procedural graph reads as a low-contrast technical background; the six delivered images are only visible during loading, reduced motion, or WebGL failure. This enhancement makes the four chapter plates part of the normal desktop composition while retaining the procedural graph as a depth and structure layer.

The reference is the motion grammar of the Persona 3 Reload official site: large dominant imagery, asymmetric cropping, flat high-contrast fields, angled transitions, and clear foreground/background speed separation. MO must not copy its characters, logos, typography, audio, icons, proprietary illustrations, or exact compositions.

## 2. Chosen Approach

Use a hybrid DOM artwork stage plus the existing route-local WebGL scene.

```text
paper/grain field
  -> DOM artwork stage (four delivered plates, fragment mask, flat cut fields)
  -> transparent WebGL stage (grid, nodes, edges, particles, camera depth)
  -> semantic DOM content (headings, copy, links, focus targets)
```

The images remain DOM assets resolved through the existing `import.meta.glob` manifest. They do not become Three.js textures, so WebGL startup, memory use, error recovery, and optional asset behavior remain independent.

This design supersedes the earlier M16-D constraint that chapter plates appear only in static/reduced-motion fallback. The retained constraint is that the WebGL scene never waits for or loads raster textures.

## 3. Visual Composition

### 3.1 Hero

- Keep the stable left copy and CTAs within a calm 38-42% reading zone.
- Make chapter plate 01 the dominant right-side silhouette, occupying 62% of the desktop stage with a deliberate crop rather than a faint background wash.
- Add one ink cut field and one cobalt cut field behind the plate. Both use flat color and angled polygon edges.
- Use the fragment mask as a low-opacity foreground registration layer, not as a full-screen texture.
- Keep the paper grain at 3-6% opacity across the stage.
- Keep the `01 / 定义问题` anchor visible at the lower hero boundary as the next-section signal.

### 3.2 Chapter changes

Each of the four plates has a distinct active composition:

1. Problem: dispersed left-to-right tension with an incomplete boundary.
2. Evidence: the network moves toward center and exposes the contradiction junction.
3. Control: the amber gate aligns with the primary execution route.
4. Version: layered snapshots stack toward the final route while one pending branch remains visible.

Only the active plate is visually dominant. During the transition window, the outgoing and incoming adjacent plates may remain as clipped traces at no more than 0.12 opacity. All non-adjacent plates have zero opacity, so four full images never compete simultaneously.

## 4. Motion Grammar

### 4.1 Route entry

The first 600-800 ms uses a staged reveal:

1. paper field and coordinate line appear;
2. ink and cobalt cut fields enter from opposing diagonal edges;
3. the active plate reveals through an angled clip;
4. WebGL grid and structural lines settle behind it;
5. title, copy, CTAs, and next-chapter marker finish in order.

The entry runs once. It must not restart because of query updates or Canvas performance changes.

### 4.2 Scroll progression

- Plate position, scale, opacity, and clip state derive deterministically from normalized chapter progress.
- The artwork stage moves at a medium rate, WebGL camera/geometry at a slower depth rate, and fragment/registration marks at a faster foreground rate.
- Chapter transitions use asymmetric motion: the outgoing plate is cut away laterally while the incoming plate resolves from a different diagonal direction.
- Camera movement should create meaningful chapter reframing; ambient drift remains secondary and bounded.
- Text and controls do not continuously move once their section is readable.

### 4.3 Pointer motion

No pointer-following effect is required for this slice. Scroll and bounded ambient depth provide the interaction. This avoids a second event/RAF system and keeps the stage predictable on touch devices.

## 5. Components And Boundaries

### `WelcomeArtworkStage`

- Resolves the existing six assets through `welcomeArtwork.ts`.
- Receives `activeChapter`, normalized `chapterProgress`, and `reducedMotion`.
- Renders decorative images and cut fields only; all content is `aria-hidden` and `pointer-events: none`.
- Applies a pure per-plate presentation model using CSS custom properties.

### `WelcomeSceneBoundary`

- Mounts exactly one `WelcomeArtworkStage` as its first child in normal, loading, static-only, and WebGL-error modes.
- Mounts the lazy Canvas above the artwork stage only when motion policy allows it.
- Never duplicates raster plates across the normal and fallback branches.

### `artworkPresentation.ts`

- Exposes a pure `getArtworkPresentation(progress, chapterIndex, reducedMotion)` function.
- Clamps invalid input and returns opacity, x/y offset, scale, rotation, and clip amount.
- Reduced motion returns one discrete active plate without translation or rotation.

### `WelcomeScene`

- Keeps one Canvas only on `/welcome`.
- Uses a transparent WebGL background so the artwork stage is visible.
- Retains adaptive DPR, particle caps, visibility pause, performance fallback, and lifecycle cleanup.
- Raises structural contrast enough to connect with the plate without obscuring it.

### `WelcomeStaticBackdrop`

- Renders only the structural CSS lines and nodes used when Canvas is loading, disabled, or failed.
- Does not resolve or render raster artwork; the sibling `WelcomeArtworkStage` already owns it.
- Remains decorative and must not duplicate visible semantic content.

## 6. Responsive And Accessibility Rules

- At 1440 px and above, the plate is a dominant right-side subject and the left reading zone stays calm.
- At 768-1279 px, crop the plate around its meaningful central 70% and reduce cut-field coverage before reducing copy width.
- At 390 px, retain one clear relationship from the plate, keep both CTAs and the next-chapter signal visible, and prevent horizontal overflow.
- Under `prefers-reduced-motion`, skip WebGL, route-entry translation, plate travel, rotation, and clip animation. Show one static plate per active chapter.
- Decorative layers remain hidden from assistive technology. The page retains one `main`, semantic headings, DOM links, keyboard focus, and complete meaning without any image or Canvas.

## 7. Performance And Failure Behavior

- Do not add dependencies, another Canvas, another global store, or a persistent application-owned RAF.
- Do not load artwork from Agent or Task workbench modules.
- Missing images continue to select the CSS/procedural fallback.
- WebGL failure leaves the artwork and semantic DOM intact.
- Page visibility pauses the Canvas; navigating away removes the Canvas and all Welcome listeners.
- Keep the main workbench chunk below 500 kB raw and preserve the lazy Welcome/Three split.

## 8. TDD And Visual Acceptance

Automated checks:

- RED/GREEN tests for the pure artwork presentation model, including chapter boundaries, invalid input, adjacent traces, and reduced motion.
- Component tests proving delivered art appears in normal mode as well as static/error mode.
- Existing asset manifest, WebGL boundary, lifecycle, accessibility, router, and architecture tests remain green.
- Full Vitest/contract, TypeScript, ESLint, and production build gates pass.

Browser checks:

- Inspect 390x844, 768x1024, 1280x800, 1440x900, and 1600x1000.
- Body/main horizontal overflow is zero; there is one main and at most one Canvas.
- The hero plate is clearly visible in normal WebGL mode and does not reduce text/CTA contrast.
- Normal-motion Canvas samples are nonblank and change over time; leaving `/welcome` removes it.
- Reduced-motion and forced WebGL failure retain component/runtime test evidence when the browser cannot emulate those states.
- Save and inspect final desktop/mobile screenshots before accepting the design.

## 9. Known Artwork Limitation

The four chapter plates and fragment mask are currently 1254x1254, not the requested native 2048x2048. They have real alpha and meet all byte budgets. Development and visual QA may proceed, but the completion report must record the resolution shortfall for later native-resolution replacement.
