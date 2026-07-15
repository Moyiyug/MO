# Welcome Asset Drop

This directory reserves the M16-D Welcome artwork contract. Do not add placeholder images with these names.

Reserved asset base names:

```text
welcome-chapter-01-problem
welcome-chapter-02-evidence
welcome-chapter-03-control
welcome-chapter-04-version
welcome-paper-grain
welcome-fragment-mask
```

Accepted production formats:

- Chapter plates and fragment mask: `.webp` preferred, transparent `.png` accepted.
- Paper grain: `.webp` preferred, `.png` accepted, high-quality `.jpg`/`.jpeg` accepted.
- Chroma-key sources ending in `-key.png` are staging files and must not be placed in this directory.

All six files are produced from:

```text
docs/superpowers/specs/2026-07-15-m16-d-image2-prompts.md
```

Development contract:

- Welcome code must discover supported extensions optionally, prefer WebP over PNG over JPEG for the same base name, and render the CSS/procedural fallback while they are absent.
- Do not use direct static imports that make a missing image fail TypeScript or Vite builds.
- Do not commit blank, 1-pixel, copied, or generated placeholder files under the reserved names.
- The final M16-D completion gate, not the early implementation tasks, requires all six production asset base names in an accepted format.
- Chapter plates and the fragment atlas require real alpha; the paper grain remains opaque.
- Production total must remain at or below 1.8 MB.
