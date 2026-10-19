import { describe, expect, it } from 'vitest'

import stylesheet from '../../index.css?raw'

describe('P7 visual language CSS contract', () => {
  it('defines grain, tokens and hexagon utilities without new dependencies', () => {
    expect(stylesheet).toContain('--mo-cobalt: #2F4FD0')
    expect(stylesheet).toContain('.mo-grain::after')
    expect(stylesheet).toContain('feTurbulence')
    expect(stylesheet).toMatch(/\.mo-hex\s*\{[^}]*clip-path:\s*polygon\(/)
  })

  it('keeps grain static (no animation) and puts it behind content', () => {
    const grain = stylesheet.match(/\.mo-grain::after\s*\{[^}]*\}/)?.[0] ?? ''
    expect(grain).not.toContain('animation')
    expect(grain).toContain('z-index: -1')
    expect(grain).toContain('pointer-events: none')
  })

  it('disables every P7 animation for reduced motion', () => {
    const block = stylesheet.slice(stylesheet.indexOf('P7 visual language'))
    expect(block).toMatch(/prefers-reduced-motion: reduce\)\s*\{[\s\S]*\.mo-op-reveal[\s\S]*animation: none/)
    expect(stylesheet).toMatch(/\.mo-bp-stage\[data-reduced-motion='true'\] \.mo-bp-layer \{ animation: none; \}/)
  })

  it('makes the welcome wordmark cobalt and the closing section light', () => {
    expect(stylesheet).toMatch(/\.mo-welcome-hero h1\s*\{[^}]*color:\s*var\(--mo-cobalt\)/)
    const final = stylesheet.match(/\.mo-welcome-final\s*\{[^}]*\}/)?.[0] ?? ''
    expect(final).not.toContain('var(--mo-ink);\n  }')
    expect(final).toContain('--mo-canvas-grey')
    expect(final).toContain('border-top: 1px solid var(--mo-cobalt)')
    expect(final).toContain('min-height: var(--mo-welcome-viewport)')
    expect(final).toContain('justify-content: flex-start')
    expect(final).not.toContain('justify-content: center')
    expect(final).not.toContain('62svh')
    expect(final).not.toContain('0.5rem')
    expect(stylesheet).toContain('.mo-welcome-stage')
  })

  it('no longer ships the heavy black cut shapes or raster plates', () => {
    expect(stylesheet).not.toContain('mo-welcome-cut-ink')
    expect(stylesheet).not.toContain('mo-welcome-artwork-plate')
  })
})

describe('chapter pose transitions', () => {
  it('uses 0.6–0.9s transitions and drops them for reduced motion', () => {
    expect(stylesheet).toMatch(/\.mo-fig-move \{\s*transition:\s*transform 800ms/)
    expect(stylesheet).toMatch(/data-reduced-motion='true'\] \.mo-fig-move,[\s\S]*transition: none/)
    expect(stylesheet).toMatch(/prefers-reduced-motion: reduce\) \{\s*\.mo-fig-move/)
  })
})
