# Welcome Asset Drop

This directory reserves the M16-D Welcome artwork contract. Do not add placeholder images with these names.

Final files:

```text
welcome-chapter-01-problem.webp
welcome-chapter-02-evidence.webp
welcome-chapter-03-control.webp
welcome-chapter-04-version.webp
welcome-paper-grain.webp
welcome-fragment-mask.webp
```

All six files are produced from:

```text
docs/superpowers/specs/2026-07-15-m16-d-image2-prompts.md
```

Development contract:

- Welcome code must discover these assets optionally and render the CSS/procedural fallback while they are absent.
- Do not use direct static imports that make a missing image fail TypeScript or Vite builds.
- Do not commit blank, 1-pixel, copied, or generated placeholder files under the reserved names.
- The final M16-D completion gate, not the early implementation tasks, requires all six production assets.
- Chapter plates and the fragment atlas require real alpha; the paper grain remains opaque.
- Production total must remain at or below 1.8 MB.
