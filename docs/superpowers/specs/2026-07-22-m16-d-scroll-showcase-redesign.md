# M16-D Welcome Scroll Showcase Redesign

**Date:** 2026-07-22

**Status:** Approved direction B; written-spec review pending

**Scope:** `/welcome` product presentation and scroll interaction only

**Related requirements:** P-001~P-011, F-010, F-016~F-020, R-001~R-004

## 1. Objective

Turn `/welcome` from a long page that merely swaps four illustrations into MO's
strongest B-intensity product presentation surface. The first wheel input must
produce a visible response, each chapter must demonstrate a recognizable MO
product state, and scrolling must drive a coherent foreground, artwork, DOM,
and WebGL timeline.

The motion reference is the expressive grammar of the Persona 3 Reload
official site: dominant imagery, asymmetric crops, flat high-contrast cuts,
short held compositions, and clear foreground/background speed separation.
MO must not copy its characters, logo, typography, audio, proprietary artwork,
icons, or exact composition.

The Welcome route remains an optional presentation route. It never changes a
task, conversation, plan, approval, evidence item, artifact, or report state.

## 2. Current Failure And Required Correction

The current implementation measures only the chapter container. While the hero
scrolls, progress remains zero, so the first substantial wheel movement has no
scene response. Later progress is split at fixed 25 percent intervals even
though the real section geometry does not align with those thresholds.

The active plate currently moves by less than one percent after a typical
100-pixel wheel movement, clip and rotation changes are similarly small, and
the cut fields, fragment layer, registration marks, and most WebGL structure do
not share the scroll timeline. Existing QA samples four global scroll ratios
and checks the active index; that proves image switching, not perceptible
wheel-driven interaction.

The redesign must therefore:

- include the hero in scroll measurement;
- derive chapter state from measured section geometry, not global quartiles;
- give artwork, product vignette, foreground marks, and WebGL distinct motion;
- show actual MO product concepts rather than only abstract illustrations;
- verify intermediate scene phases and the first wheel response.

## 3. Chosen Interaction Model

Use **chapter soft-snap with short sticky holds**.

- Never cancel wheel or touch input and never call `preventDefault`.
- Use native scrolling as the source of truth.
- On desktop with a fine pointer and normal motion, use route-local
  `scroll-snap-type: y proximity` and chapter snap anchors.
- Give each desktop chapter an approximately `160svh` track with a one-viewport
  sticky composition.
- On tablet, retain the sticky composition but disable snapping and velocity
  impulse.
- On mobile and reduced motion, use ordinary document flow without sticky
  holds, snapping, or movement-based storytelling.

This retains browser and assistive navigation while creating a deliberate
P3R-inspired sequence. Hard scroll locking and fully free continuous scrolling
are explicitly rejected: the former hijacks navigation and the latter does not
create a strong enough held product composition.

## 4. Product Storyboard

The hero is a prologue followed by four product chapters. Existing chapter art
remains the dominant visual subject; a new lightweight DOM vignette makes the
product capability inspectable. These vignettes are static Welcome-only
facsimiles, not imported workbench components and not interactive simulations.

### 4.1 Prologue: MO

The first wheel input separates the MO title, chapter-01 plate, cobalt and ink
cuts, foreground registration marks, and WebGL camera at different speeds. The
composition moves directly toward the first product chapter; the hero is no
longer a dead zone.

### 4.2 Problem: PlanMode

Show a compact product slice for research goal, unknowns, clarification, and a
proposed plan awaiting approval. Plan steps resolve from linework into stable
rows. The visual demonstrates that MO structures a research plan rather than
behaving as a generic chat box.

### 4.3 Evidence: Traceable Claims

Show a claim, linked sources, strength, and one explicit contradiction. Evidence
connections converge during the middle phase while the contradiction junction
cuts against the dominant route. Weak or conflicting evidence stays visible.

### 4.4 Control: Approval-Gated Workflow

Show workflow nodes, a checkpoint, and a `waiting_user` approval boundary. The
visual timeline may pass through the composition, but the illustrated gate
remains closed. Animation must never imply that a real approval occurred.

### 4.5 Version: ResearchArtifact And Report V3

Show an artifact version rail, a quality gate, and report snapshots. An older
snapshot recedes as the newer snapshot enters, while a pending branch remains
visible. The scene communicates append-only versions rather than overwriting or
pretending unresolved work is complete.

The chapter heading and description remain semantic HTML and carry the complete
meaning. Product vignettes and all decorative graphics are `aria-hidden` and
`pointer-events: none` to avoid presenting false controls to assistive users.

## 5. Architecture And Boundaries

### `welcomeTimeline.ts`

Own pure timeline calculations and types. It receives normalized geometry and
the previous scroll sample and returns:

```ts
interface WelcomeTimelineState {
  pageProgress: number
  heroProgress: number
  activeChapter: 0 | 1 | 2 | 3
  chapterProgress: number
  phase: 'approach' | 'reveal' | 'resolve' | 'exit'
  direction: -1 | 0 | 1
  velocity: number
}
```

All numeric output is finite and clamped. `velocity` is normalized and clamped
to `0..1`; it can influence decorative overshoot only. Active chapter and
semantic state never depend on velocity.

### `useWelcomeScrollTimeline.ts`

Measure the Welcome root, hero, chapter tracks, and actual scroll root. On
scroll or resize, schedule at most one `requestAnimationFrame`, read all needed
geometry in one pass, and update the pure timeline state. The hook also applies
the route-local snap class to the scroll root and removes that class, listeners,
and a pending frame on cleanup.

Do not add a global store, `IntersectionObserver` plus a second competing state
machine, a persistent application-owned RAF, or a wheel event handler.

### `WelcomeView`

Own refs for the root, hero, and four chapter tracks, call the timeline hook,
and pass one state object down. The scene boundary continues to mount at most
one Canvas and stays route-local.

### `WelcomeChapters` And `WelcomeProductShowcase`

Render four measured chapter tracks. Each track contains a sticky one-viewport
composition with the existing semantic copy and one Welcome-only product
vignette. `WelcomeProductShowcase` uses static local data and no API, Query,
Zustand, Service, Repository, or workbench component import.

### `WelcomeArtworkStage`

Consume the timeline state through a pure presentation model. Drive plate
position, scale, opacity, rotation, and angled clip, plus independent CSS
variables for the ink cut, cobalt cut, fragments, and registration marks. Only
the active plate is dominant; adjacent plates may appear as traces at no more
than 0.12 opacity.

### `WelcomeScene`

Continue using one transparent, route-lazy Canvas. Camera pose, roll, structural
groups, and depth emphasis consume measured chapter progress. Ambient motion is
secondary and must not be used as evidence that wheel interaction works.

No implementation may import Three/R3F/Drei from Agent or Task modules, load
raster plates as WebGL textures, or make the Canvas carry required text or
controls.

## 6. Timeline And Layer Motion

The hero uses a short travel range based on viewport height so the first
100-pixel movement has a material effect. Chapter progress is computed from the
actual track top and its scrollable travel (`track height - viewport height`),
not from the total page ratio.

Each chapter uses four deterministic local phases:

| Progress | Phase | Required behavior |
|---|---|---|
| `0.00-0.18` | approach | Prior scene cuts out; background camera begins reframing. |
| `0.18-0.42` | reveal | Dominant plate and product vignette enter through different angled masks. |
| `0.42-0.72` | resolve | Product relationships complete; semantic copy is stable and readable. |
| `0.72-1.00` | exit | Foreground marks accelerate and the next scene begins its cross-cut. |

Motion depth uses four distinct rates:

- WebGL background/camera: slow depth rate;
- raster artwork and flat cuts: medium rate;
- product vignette: medium-fast reveal rate, then stable;
- fragment and registration foreground: fastest rate with bounded velocity
  impulse.

Text and controls do not continuously drift once readable. Direction reversal
must reverse decorative travel without replaying entry keyframes or changing
business meaning. Route-entry animation still runs once only.

At 1440x900, the first 100 pixels of scrolling must change the dominant plate's
horizontal position by at least 4 percent of its frame, change its clip by at
least 10 percentage points, and start the product-vignette transition. These
are acceptance thresholds, not ambient-animation measurements.

## 7. Responsive And Accessibility Rules

### Desktop: `>=1280px`

- Enable `160svh` chapter tracks, sticky composition, proximity snap, all four
  depth rates, and bounded velocity impulse.
- Allocate approximately 60 percent of the stage to dominant art and product
  visualization while preserving a calm copy zone.
- Keep headings, descriptions, CTAs, and the next-chapter signal unobscured.

### Tablet: `768-1279px`

- Retain a shorter sticky timeline.
- Disable scroll snap and velocity impulse.
- Reduce cut coverage and product-vignette density before reducing copy width.

### Mobile: `<768px`

- Use normal vertical sections without sticky holds or scroll snap.
- Present one legible art relationship and one compact product vignette per
  chapter.
- Keep both hero CTAs, final CTAs, focus rings, text selection, and vertical
  scrolling available with zero body/main horizontal overflow.

### Reduced motion

- Do not mount Canvas.
- Disable snap, sticky narrative holds, translation, rotation, clip animation,
  velocity impulse, and long route-entry animation.
- Render a static active plate and product vignette in ordinary document flow.
- Do not use animation as the only indication of chapter or product state.

Decorative layers stay `aria-hidden`, non-interactive, and behind focusable
content. The page retains one `main`, semantic heading order, keyboard-readable
links, and complete meaning without images or Canvas.

## 8. Failure And Lifecycle Behavior

- Missing raster art leaves the CSS structural field and product vignette
  intact.
- WebGL loading or failure leaves one artwork stage, product vignettes, and all
  semantic content intact; no duplicate raster stage is mounted.
- Page visibility continues to pause Canvas rendering.
- Navigating away removes Canvas, the route-local snap class, all Welcome
  listeners, and any scheduled timeline frame.
- Browser back/forward restores the route without accumulating listeners or
  replaying product state as a real action.
- The implementation adds no dependency, API request, model call, download, or
  backend mutation.

## 9. TDD And Verification

### Pure-model tests

- hero progress responds at the first scroll sample;
- measured chapter geometry selects the correct active chapter;
- all four local phase boundaries are exact in both directions;
- invalid geometry, time, and scroll input remains finite and clamped;
- direction and normalized velocity are deterministic and bounded;
- reduced motion returns discrete, non-translating presentation states;
- artwork, product vignette, foreground, and camera models produce materially
  different values at approach, reveal, resolve, and exit.

### Component and architecture tests

- four product vignettes map to PlanMode, Evidence, Approval, and Report V3;
- vignettes are decorative, non-interactive, and never import workbench state;
- the hero and all four tracks are registered with the timeline hook;
- pending, resolved, rejected-WebGL, missing-art, and reduced-motion paths keep
  one artwork stage and at most one Canvas;
- route exit removes the snap class, listeners, pending frame, and Canvas;
- existing asset manifest, accessibility, route, and bundle-boundary tests stay
  green.

### Browser acceptance

Inspect `390x844`, `768x1024`, `1280x800`, `1440x900`, and `1600x1000`.

- Use real incremental wheel input through every chapter, not only four direct
  `scrollTo` samples.
- At 1440x900, capture hero start and the first 100-pixel response.
- For every chapter, capture approach, resolve, and exit frames and verify that
  the vignette, dominant art, foreground, and WebGL framing visibly differ.
- Confirm one `main`, at most one Canvas, zero body/main horizontal overflow,
  readable text/CTA contrast, no incoherent overlap, and correct soft-snap
  release.
- Verify reduced motion in a real browser context and verify route
  `/welcome -> /agent/new -> back -> /tasks` removes/restores Canvas and
  listeners correctly.
- Canvas pixel checks must prove nonblank rendering and route lifecycle only.
  They must not be used as the sole proof of wheel response because ambient
  animation also changes the frame.

Run the full front-end gates:

```powershell
npm.cmd run test
npm.cmd exec -- tsc -b --pretty false
npm.cmd run lint
npm.cmd run build
```

## 10. Scope Exclusions And Known Limitation

This change does not modify backend contracts, PlanMode, approval gates,
`waiting_user`, evidence semantics, ResearchArtifact versions, report state,
Agent/Task layouts, canonical routing, or the global data-request architecture.

The current four chapter plates and fragment mask are 1254x1254 rather than the
requested native 2048x2048. They remain valid functional assets and may be
replaced later under the same reserved names. The resolution shortfall must
remain recorded in the completion report and is not solved by this interaction
redesign.
