# M16-D Image2 Asset Prompts

**Date:** 2026-07-15

**Model:** image2 / `gpt-image-2`

**Related brief:** `docs/superpowers/specs/2026-07-15-m16-d-art-asset-brief.md`

## 1. Output Map

Generate one image per prompt. Use the exact final filenames below.

| # | Preferred file | Accepted fallback | Size | Background | Target size |
|---:|---|---|---:|---|---:|
| 1 | `welcome-chapter-01-problem.webp` | transparent `.png` | 2048 x 2048 | Transparent | <= 350 KB optimized |
| 2 | `welcome-chapter-02-evidence.webp` | transparent `.png` | 2048 x 2048 | Transparent | <= 350 KB optimized |
| 3 | `welcome-chapter-03-control.webp` | transparent `.png` | 2048 x 2048 | Transparent | <= 350 KB optimized |
| 4 | `welcome-chapter-04-version.webp` | transparent `.png` | 2048 x 2048 | Transparent | <= 350 KB optimized |
| 5 | `welcome-paper-grain.webp` | `.png`, high-quality `.jpg`/`.jpeg` | 1024 x 1024 | Opaque | <= 120 KB optimized |
| 6 | `welcome-fragment-mask.webp` | transparent `.png` | 2048 x 2048 | Transparent | <= 250 KB optimized |

Place all six optimized final files in:

```text
apps/web/src/features/welcome/assets/
```

`gpt-image-2` does not provide native transparent output through the Image API. For prompts 1-4 and 6, generate the requested flat `#00ff00` background and remove it before exporting WebP or PNG. If you prefer to leave chroma removal for the next development session, place the five raw PNG files in `tmp/imagegen/incoming/` with `-key.png` appended to the base filename.

Recommended generation settings:

```text
quality: medium or high
output: PNG for chroma-key sources; WebP for the paper grain
no prompt augmentation that adds text, people, robots, logos, or generic AI symbols
one image per prompt, not six variants of one prompt
```

## 2. Prompt 01 - Problem Framing

Final file: `welcome-chapter-01-problem.webp`

```text
Use case: stylized-concept
Asset type: transparent chapter plate for a research product welcome page
Primary request: an original abstract editorial research diagram showing an unresolved problem beginning to take shape
Scene/backdrop: perfectly flat solid #00ff00 chroma-key background for local removal, one uniform color with no texture or lighting variation
Subject: five to nine disconnected question-like geometric marks, sparse coordinate ticks, incomplete boundary lines, a few detached paper fragments, and one emerging research frame; relationships should be meaningful rather than random network wallpaper
Style/medium: crisp technical drafting mixed with restrained scanned ink, dry-brush hatching, registration marks, and flat cut-paper geometry; opaque marks only
Composition/framing: square 2048 composition; keep the left 42 percent visually quiet for DOM copy; place the primary cluster in the right half; preserve 12 percent outer padding; keep the central 70 percent meaningful for mobile cropping
Color palette: cobalt #1251B4, ink #0D1822, tiny electric-cyan #00C7E6 accents; never use green inside the subject
Materials/textures: crisp 3-6 px primary lines, 1-3 px secondary lines, sparse halftone and hatch fields, no soft transparency
Text: none
Constraints: background must remain perfectly uniform #00ff00; no shadows, gradients, reflections, floor plane, glow, watermark, letters, digits, words, UI controls, icons, logo, person, character, robot, brain, magnifying glass, or light bulb; fully original composition; clean separated edges for chroma removal
Avoid: generic AI imagery, decorative tangle, photographic objects, blue-green colors close to the key, copyrighted visual motifs
```

## 3. Prompt 02 - Evidence Tracing

Final file: `welcome-chapter-02-evidence.webp`

```text
Use case: stylized-concept
Asset type: transparent chapter plate for a research product welcome page
Primary request: an original abstract editorial evidence-tracing diagram where sources become a verifiable claim network
Scene/backdrop: perfectly flat solid #00ff00 chroma-key background for local removal, one uniform color with no texture or lighting variation
Subject: eight to fourteen source and claim nodes with visibly different geometric silhouettes, directed connections with clear endpoints, citation-like brackets without text, one contradiction split where two paths disagree, and one gap that remains unresolved
Style/medium: crisp technical drafting mixed with restrained scanned ink, dry-brush hatching, registration marks, and flat cut-paper geometry; opaque marks only
Composition/framing: square 2048 composition; keep the left 42 percent visually quiet for DOM copy; place the primary network in the right half; preserve 12 percent outer padding; keep the central 70 percent meaningful for mobile cropping
Color palette: cobalt #1251B4, ink #0D1822, tiny electric-cyan #00C7E6 accents; never use green inside the subject
Materials/textures: crisp 3-6 px primary lines, 1-3 px secondary lines, sparse halftone and hatch fields, no soft transparency
Text: none
Constraints: every connector has endpoints and direction; the contradiction junction must be visually understandable; background must remain perfectly uniform #00ff00; no shadows, gradients, reflections, floor plane, glow, watermark, letters, digits, words, UI controls, icons, logo, person, character, robot, or generic AI symbol; fully original composition; clean separated edges for chroma removal
Avoid: random constellation wallpaper, dense spaghetti lines, photographic objects, blue-green colors close to the key, copyrighted visual motifs
```

## 4. Prompt 03 - Controlled Execution

Final file: `welcome-chapter-03-control.webp`

```text
Use case: stylized-concept
Asset type: transparent chapter plate for a research product welcome page
Primary request: an original abstract editorial diagram of controlled execution with a visible approval stop and durable resume path
Scene/backdrop: perfectly flat solid #00ff00 chroma-key background for local removal, one uniform color with no texture or lighting variation
Subject: an ordered lower-left to upper-right route made of structured steps, a clear amber approval gate that interrupts the route, a checkpoint mark before the gate, a paused branch, and a resumed cobalt path after approval; the gate reads as a deliberate decision boundary rather than an error
Style/medium: crisp technical drafting mixed with restrained scanned ink, dry-brush hatching, registration marks, and flat cut-paper geometry; opaque marks only
Composition/framing: square 2048 composition; keep the left 42 percent visually quiet for DOM copy; place the primary route in the right half; preserve 12 percent outer padding; keep the central 70 percent meaningful for mobile cropping
Color palette: cobalt #1251B4 and ink #0D1822 for structure, approval amber #CA8A00 only at the gate, tiny electric-cyan #00C7E6 accents; never use green inside the subject
Materials/textures: crisp 3-6 px primary lines, 1-3 px secondary lines, sparse halftone and hatch fields, no soft transparency
Text: none
Constraints: background must remain perfectly uniform #00ff00; no shadows, gradients, reflections, floor plane, glow, watermark, letters, digits, words, UI controls, icons, logo, person, character, robot, warning explosion, or generic AI symbol; fully original composition; clean separated edges for chroma removal
Avoid: red error styling, chaotic network, photographic objects, blue-green colors close to the key, copyrighted visual motifs
```

## 5. Prompt 04 - Versioned Conclusions

Final file: `welcome-chapter-04-version.webp`

```text
Use case: stylized-concept
Asset type: transparent chapter plate for a research product welcome page
Primary request: an original abstract editorial diagram of versioned research conclusions that preserves history and uncertainty
Scene/backdrop: perfectly flat solid #00ff00 chroma-key background for local removal, one uniform color with no texture or lighting variation
Subject: three to four offset document-like planes suggesting append-only snapshots, a narrow diff seam, linked evidence marks, a resolved blueprint route, and one honest pending branch that remains open; the composition should feel settled but not perfectly certain
Style/medium: crisp technical drafting mixed with restrained scanned ink, dry-brush hatching, registration marks, and flat cut-paper geometry; opaque marks only
Composition/framing: square 2048 composition; keep the left 42 percent visually quiet for DOM copy; place the layered snapshot structure in the right half; preserve 12 percent outer padding; keep the central 70 percent meaningful for mobile cropping
Color palette: cobalt #1251B4, ink #0D1822, tiny electric-cyan #00C7E6 accents; never use green inside the subject
Materials/textures: crisp 3-6 px primary lines, 1-3 px secondary lines, sparse halftone and hatch fields, no soft transparency
Text: none
Constraints: background must remain perfectly uniform #00ff00; no shadows, gradients, reflections, floor plane, glow, watermark, letters, digits, words, UI controls, icons, logo, person, character, robot, trophy, checkmark badge, or generic AI symbol; fully original composition; clean separated edges for chroma removal
Avoid: implying total certainty, single irreversible answer, photographic objects, blue-green colors close to the key, copyrighted visual motifs
```

## 6. Prompt 05 - Paper Grain

Final file: `welcome-paper-grain.webp`

```text
Use case: stylized-concept
Asset type: seamless paper-grain texture for a research product welcome page
Primary request: a subtle seamless neutral paper and scanner grain tile, evenly distributed with no focal mark
Scene/backdrop: full-frame flat paper surface
Subject: very fine cool-gray fibers, faint scanner speckle, restrained micro grain, and barely visible registration dust
Style/medium: high-resolution scanned paper texture, matte and understated, suitable for overlay at 4 to 8 percent opacity
Composition/framing: square edge-to-edge tile; opposite edges must join seamlessly; no border, vignette, center highlight, or directional lighting
Color palette: near-white paper #F7FBFE with only cool gray-blue variation; no cobalt shapes and no warm beige cast
Materials/textures: fine paper tooth and scanner grain, no creases or large stains
Text: none
Constraints: seamless tiling, even density, no shadows, gradient, objects, handwriting, letters, digits, watermark, logo, frame, or obvious repeated motif
Avoid: beige scrapbook paper, crumpled paper, coffee stains, dramatic noise, photographic desk scene
```

## 7. Prompt 06 - Fragment Mask Atlas

Final file: `welcome-fragment-mask.webp`

```text
Use case: stylized-concept
Asset type: transparent alpha-mask atlas for a research product welcome page
Primary request: a clean 4 by 4 atlas of sixteen distinct opaque black graphic fragments for use as CSS masks
Scene/backdrop: perfectly flat solid #00ff00 chroma-key background for local removal, one uniform color with no texture or lighting variation
Subject: sixteen separated cells, each containing exactly one original black shape: torn-paper edge, dry-brush stroke, hatch patch, registration cross, clipped corner, fractured plane, rough underline, circular scan mark, and other restrained research-drafting fragments; shapes never touch cell boundaries
Style/medium: crisp opaque black mask shapes with controlled scanned-ink edge variation
Composition/framing: exact 4 by 4 grid alignment without visible grid lines; equal cell dimensions; generous padding inside every cell; no overlap between cells
Color palette: pure or near-black subject only; never use green inside any shape
Materials/textures: opaque silhouettes, crisp enough for masking, no soft shadows or translucent haze
Text: none
Constraints: background must remain perfectly uniform #00ff00; exactly sixteen separated shapes; no words, letters, digits, logos, icons, people, characters, shadows, gradients, reflections, watermark, or extra decoration; clean separated edges for chroma removal
Avoid: random splatter covering multiple cells, soft smoke, photographic objects, copyrighted visual motifs
```

## 8. Final Placement Check

Before returning the six files, verify:

- filenames match the output map exactly;
- chapter plates and mask atlas have real alpha, not a green background;
- transparent edges have no green fringe;
- no generated text, pseudo-text, watermark, person, robot, or logo appears;
- the left 42% of each chapter plate stays quiet;
- all assets use sRGB and meet their byte budgets;
- total size is <= 1.8 MB.
