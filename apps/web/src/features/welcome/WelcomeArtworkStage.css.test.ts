import { describe, expect, it } from 'vitest'

import stylesheet from '../../index.css?raw'
import researchGridSource from './scene/ResearchGrid.tsx?raw'

describe('Welcome artwork stage CSS contract', () => {
  it('defines a flat angled stage driven by presentation variables', () => {
    expect(stylesheet).toContain('.mo-welcome-artwork-stage')
    expect(stylesheet).toContain('.mo-welcome-cut-ink')
    expect(stylesheet).toContain('.mo-welcome-cut-cobalt')
    expect(stylesheet).toContain('.mo-welcome-artwork-plate-frame')
    expect(stylesheet).toContain('opacity: var(--mo-art-opacity)')
    expect(stylesheet).toContain('var(--mo-art-rotation)')
    expect(stylesheet).toContain('var(--mo-art-clip)')
    expect(stylesheet).toMatch(/clip-path:\s*polygon\(/)
  })

  it('uses a bounded one-time reveal and a static reduced-motion state', () => {
    expect(stylesheet).toContain('@keyframes mo-welcome-cut-enter')
    expect(stylesheet).toContain('@keyframes mo-welcome-plate-reveal')
    expect(stylesheet).toContain('700ms')
    expect(stylesheet).toContain("[data-reduced-motion='true']")
    expect(stylesheet).toMatch(
      /\[data-reduced-motion='true'\][\s\S]*animation:\s*none/,
    )
  })

  it('defines explicit mobile and tablet artwork crops', () => {
    expect(stylesheet).toContain('@media (max-width: 767px)')
    expect(stylesheet).toContain('@media (min-width: 768px) and (max-width: 1279px)')
    expect(stylesheet).toContain('.mo-welcome-artwork-fragments')
    expect(stylesheet).toContain('.mo-welcome-registration')
  })

  it('raises the procedural grid contrast behind the dominant plate', () => {
    expect(researchGridSource).toContain('opacity={0.16}')
  })
})
