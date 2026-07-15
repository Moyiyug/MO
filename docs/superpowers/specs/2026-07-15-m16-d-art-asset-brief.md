# M16-D Welcome Art Asset Brief

**Date:** 2026-07-15

**Status:** Ready for production

**Scope:** `/welcome` static fallback and visual texture only

**Related design:** `2026-07-14-m16-dynamic-research-atlas-design.md`

## 1. Purpose

M16-D uses a procedural Three.js scene for motion and a small original 2D art pack for the static/reduced-motion fallback. Artwork is decorative and must never contain required text, controls, status, evidence, or approval information.

The code can start before the artwork arrives. The final visual checkpoint requires the production exports below.

## 2. Required Deliverables

Create six production assets. Keep the four chapter plates transparent so the application can place them over MO's paper field at desktop and mobile sizes.

| Preferred file | Accepted fallback | Content | Master size | Production target |
|---|---|---|---:|---:|
| `welcome-chapter-01-problem.webp` | transparent `.png` | Scattered questions, disconnected nodes, one emerging research boundary | 2048 x 2048 | <= 350 KB optimized |
| `welcome-chapter-02-evidence.webp` | transparent `.png` | Sources becoming a traceable node/edge network, including one visible contradiction junction | 2048 x 2048 | <= 350 KB optimized |
| `welcome-chapter-03-control.webp` | transparent `.png` | Ordered execution path, approval gate, pause/checkpoint, and resume path | 2048 x 2048 | <= 350 KB optimized |
| `welcome-chapter-04-version.webp` | transparent `.png` | Layered report snapshots, version/diff marks, resolved route plus one honest pending branch | 2048 x 2048 | <= 350 KB optimized |
| `welcome-paper-grain.webp` | `.png`, high-quality `.jpg`/`.jpeg` | Seamless neutral scan/paper grain with no lighting direction | 1024 x 1024 | <= 120 KB optimized |
| `welcome-fragment-mask.webp` | transparent `.png` | 4 x 4 atlas of 16 torn-paper, dry-brush, hatch, and registration-mark alpha shapes | 2048 x 2048 | <= 250 KB optimized |

Production destination:

```text
apps/web/src/features/welcome/assets/
```

Keep layered source files outside the production bundle. PSD, KRA, or AFDesign are all acceptable; group layers as `line`, `node`, `plane`, `mask`, and `grain`.

## 3. Chapter Direction

### 01 - Problem framing

- Start unresolved: 5-9 disconnected marks and one incomplete boundary.
- Preserve a large quiet area so the scene feels like a question taking shape.
- Avoid magnifying glasses, light bulbs, brains, robots, or generic AI symbols.

### 02 - Evidence tracing

- Show 8-14 nodes with clearly different source/claim shapes.
- Include one crossing or split that reads as contradictory evidence, not a decorative tangle.
- Connections should have endpoints and direction; do not use random network wallpaper.

### 03 - Controlled execution

- Use a clear left-to-right or lower-left-to-upper-right sequence.
- Include an amber approval gate, a checkpoint mark, and a resumed cobalt path.
- The gate must look like a stop/decision boundary, not an error explosion.

### 04 - Versioned conclusions

- Show 3-4 offset document/plane layers to imply append-only versions.
- Use a narrow diff seam and a final blueprint route, but retain one pending branch.
- Do not imply perfect certainty or a single irreversible answer.

## 4. Visual System

Use the existing MO palette:

| Role | CSS source | sRGB reference |
|---|---|---|
| Paper | `--mo-paper` | `#F7FBFE` |
| Strong paper | `--mo-paper-strong` | `#FDFFFF` |
| Ink | `--mo-ink` | `#0D1822` |
| Cobalt structure | `--mo-blue` | `#1251B4` |
| Electric accent | `--mo-electric-cyan` | `#00C7E6` |
| Approval/waiting accent | `--mo-warning` | `#CA8A00` |

Rules:

- Use flat fields, linework, hatching, halftone, and translucent planes; do not bake gradients or drop shadows into the assets.
- Use cobalt for structure, ink for boundaries, and amber only for the controlled-execution gate.
- Keep 12% transparent safe space around every plate.
- Keep the left 42% of desktop compositions visually quiet for DOM copy.
- Keep the central 70% meaningful so mobile cropping still reads.
- At 2048 px, primary lines should be 3-6 px and secondary lines 1-3 px.
- Do not bake words, numbers, icons, UI controls, logos, or fonts into raster files. The application renders all semantic labels.
- Do not use characters, humanoid silhouettes, branded marks, proprietary motifs, or copied reference artwork.

## 5. Export Contract

- Color space: sRGB.
- Alpha: straight transparent alpha with no white or dark fringe.
- Format: WebP with alpha is preferred for line art; transparent PNG is accepted. The opaque paper grain may also use PNG or high-quality JPEG.
- Metadata: strip authoring metadata from production exports.
- File names: exact lowercase base names from the deliverables table, with one accepted extension. Never ship a `-key.png` source as a production asset.
- Total production budget: <= 1.8 MB for all six files.
- Do not upscale generated raster material; masters must be genuinely 2048 px or larger.

## 6. Acceptance Check

Artwork is ready when:

- each plate remains legible on both `#F7FBFE` and cobalt test fields;
- no transparent-edge halo is visible at 200% zoom;
- the four chapters are distinguishable without reading text;
- desktop crop at 1440 x 900 leaves the left copy region calm;
- mobile crop at 390 x 844 still shows the chapter's main relationship;
- no business meaning exists only inside the artwork;
- all six files meet their individual and total byte budgets.

Use the existing M16-B/C QA images only for palette, density, and line-language reference. They are not source assets to trace or copy.
