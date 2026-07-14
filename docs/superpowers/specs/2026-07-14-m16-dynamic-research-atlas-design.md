# M16 Dynamic Research Atlas Visual Redesign

**Date:** 2026-07-14

**Status:** Approved direction; written-spec review pending

**Scope:** M16-B visual completion and synchronized M16-C/M16-D visual boundaries

**PRD:** F-016, F-017, P-010; preserves R-001 through R-004

## 1. Decision

MO adopts **方案二：动态研究图谱（Dynamic Research Atlas）**. The product must feel like an evolving research drawing rather than a generic SaaS dashboard. The supplied references establish the visual grammar: high-key white and pale-gray fields, cobalt structural lines, sparse ink-black stage transitions, coordinate marks, numbered joints, scanned/hand-drawn texture, asymmetric editorial typography, and motion that progresses from line skeleton to partial fill to resolved content.

The reference is a grammar, not an asset source. MO will not copy characters, logos, fonts, audio, or proprietary illustrations. The official Persona 3 Reload presentation is used only to understand the balance between graphic UI and short 2D/3D transitions.

## 2. A/B Balance

- **A — readable research workstation:** conversation timelines, plans, workflow details, evidence, artifacts, comparison, reports, settings, forms, tables, and approvals.
- **B — expressive product presentation:** `/welcome`, `/agent/new`, meaningful empty/loading states, route transitions, and short completion moments.
- A and B share the same cobalt linework, numbering, grid, typography, and motion vocabulary. B increases scale, contrast, depth, cropping, and animation; it does not introduce a separate brand.
- Long-form reading surfaces settle after entrance. Required content and controls never depend on Canvas or WebGL.

## 3. M16-B Visual Completion

### 3.1 Conversation atlas

The existing conversation list remains functional and API-backed. It is redesigned as a vertical research index:

- a cobalt coordinate spine gives the list a clear reading axis;
- conversations use `C-01`, `C-02`, and similar visible sequence labels derived from display order, not persisted identifiers;
- each row exposes title, safe status label, last update, and available activity metadata;
- the selected row uses an irregular cobalt field with white text and a small horizontal displacement;
- hover/focus draws a short connector and reveals secondary metadata without changing layout width;
- pagination remains server-driven and visually reads as movement through an indexed archive;
- mobile retains the existing overlay drawer behavior and keyboard focus contract.

Loading renders a line-skeleton index. Empty state invites the first conversation. Failure distinguishes:

1. missing frontend API configuration;
2. configured service currently unreachable;
3. typed server/API failure.

Presentation uses safe, actionable language such as “Agent 服务未连接” and a retry/configuration hint. It never displays an absolute path, stack, token, base URL value, or raw response.

### 3.2 Agent entry and workspace

`/agent/new` uses a broken, asymmetric headline with structural lines and numbered prompt slices. The composer reads as a research terminal: focus pulls nearby linework toward the input, submission contracts the expressive entry surface into the stable two-column workspace, and the submitted message becomes the first timeline item.

The conversation timeline remains calm and readable. Tool, approval, waiting-user, and error cards use the atlas visual vocabulary but retain their typed semantics. Decorative lines cannot overlap text selection, focus rings, dialogs, or scrollbars.

### 3.3 Motion

Entrance order is grid, structural line, numbering/type, then content. Lines draw once; selected fields partially fill; resolved content becomes stable. Hover may use small parallax or scan movement. `prefers-reduced-motion` replaces drawing, parallax, and displacement with static composition or short opacity changes.

No persistent WebGL runs inside the active conversation or task workspaces.

## 4. M16-C — Research Task Workspace

M16-C applies the same atlas language at A intensity:

- the task stage rail becomes a numbered coordinate spine for Plan, Workflow, Artifacts, Evidence, Comparison, and Report;
- the top status guide remains the authoritative state summary and exposes exactly one primary action;
- Plan and Workflow use stable grids, short line-draw entrances, and clear waiting/approval nodes;
- Artifact navigation resembles indexed research plates, with version, provenance, evidence coverage, contradiction, and pending state visible before decorative metadata;
- Evidence and claim relationships use transient connectors and target highlighting; labels and weak/missing evidence never disappear into decoration;
- Comparison uses editorial columns and measured alignment, not floating card grids;
- Report V3 is a quiet reading surface with a version/quality spine, section navigation, and restrained lateral section transitions;
- targeted regeneration makes the new-version consequence explicit and never visually implies an in-place overwrite.

M16-C does not add full-screen WebGL, continuous parallax, or moving report prose. Its tests cover status-driven stage availability, waiting-user visibility, evidence labels, version/quality blockers, deep links, and reduced-motion-safe transitions.

## 5. M16-D — Welcome and Completion

M16-D owns the strongest B-style expression and final cross-route harmonization:

- `/welcome` is an optional four-chapter WebGL/Canvas product story; `/` still redirects directly to `/agent/new`;
- geometry assembles from research lines, nodes, fragments, and translucent planes rather than copied character art;
- chapters explain problem framing, evidence tracing, controlled execution, and versioned conclusions;
- every chapter has semantic HTML content and a static CSS fallback;
- the WebGL bundle is route-split, stops rendering when hidden or navigated away, respects device capability, and never delays workbench entry;
- M16-D consolidates shared route transitions, loading skeletons, responsive behavior, focus treatment, reduced-motion behavior, and obsolete component cleanup;
- final visual QA checks Agent and Task routes together so A/B intensity stays deliberate rather than page-by-page accidental.

## 6. Data and Architecture Boundaries

- Conversation list, detail, messages, approvals, task resources, artifacts, evidence, quality, and reports remain TanStack Query resources.
- Zustand stores only drafts, drawer state, selections, and motion/UI preferences.
- Agent and Task event controllers remain separate and reconcile against persisted API data.
- The backend remains the only source of status, approval, task progress, evidence relationships, artifact versions, and report readiness.
- Visual sequence labels are presentation-only. They are never used as API identifiers or cache keys.
- Frontend connection diagnostics may classify transport/configuration failures but must not infer task or conversation state.

## 7. Accessibility and Performance

- All text and controls meet readable contrast on both white and cobalt fields.
- Focus order follows document order; visual cropping never changes semantic order.
- Decorative layers are `aria-hidden`, non-interactive, and `pointer-events: none`.
- Motion never communicates the only instance of a status change.
- Work surfaces avoid layout shift and maintain usable scrolling at laptop and mobile widths.
- Canvas/WebGL has static fallback, device-capability fallback, reduced-motion fallback, and route-level lazy loading.

## 8. Verification and Acceptance

M16-B visual completion must prove:

- the conversation list works against persisted list/pagination/archive behavior;
- loading, empty, active, archived, configuration-missing, service-unreachable, and API-error states are visually distinct and safe;
- `/agent/new` contracts into the conversation workspace without duplicate submission or loss of the first message;
- keyboard, mobile drawer, overflow, and reduced-motion behavior remain correct;
- tests, typecheck, lint, and production build pass;
- browser screenshots at desktop and mobile show the approved atlas grammar.

M16-C and M16-D retain separate implementation plans and completion gates. This spec synchronizes their visual responsibilities; it does not mark either milestone complete.

## 9. Explicit Non-goals

- copying reference characters, logos, branded typography, or proprietary assets;
- turning work pages into a marketing site;
- persistent animation behind conversation, evidence, report, or approval text;
- changing backend schemas solely for decoration;
- hiding service failures behind a polished empty state;
- weakening PlanMode, approval, evidence, or safe-presentation contracts.
