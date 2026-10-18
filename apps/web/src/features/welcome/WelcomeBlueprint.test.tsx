import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import WelcomeBlueprint from './WelcomeBlueprint'

describe('WelcomeBlueprint', () => {
  it('is decorative, renders deterministic SVG pieces and four operation cards', () => {
    const { container, getByTestId } = render(<WelcomeBlueprint activeChapter={1} />)
    const root = getByTestId('welcome-blueprint')
    expect(root).toHaveAttribute('aria-hidden', 'true')
    expect(container.querySelectorAll('[data-testid="mosaic-blocks"]')).toHaveLength(2)
    for (const m of container.querySelectorAll('[data-testid="mosaic-blocks"]')) {
      expect(m.querySelectorAll('rect').length).toBeLessThanOrEqual(30)
    }
    expect(container.querySelector('[data-testid="bp-sector"]')).not.toBeNull()
    expect(container.querySelector('[data-testid="bp-band"]')).not.toBeNull()
    expect(container.querySelector('.mo-bp-mini')).not.toBeNull()
    expect(container.querySelector('[data-testid="coordinate-axes"]')).not.toBeNull()
    expect(container.querySelector('[data-testid="concentric-arcs"]')).not.toBeNull()
    expect(container.querySelectorAll('.mo-bp-card')).toHaveLength(4)
    expect(container.querySelectorAll('.mo-bp-card[data-active="true"]')).toHaveLength(1)
    expect(container.querySelector('.mo-bp-card[data-active="true"]')?.textContent).toContain('追溯证据')
  })

  it('renders identically twice (no Math.random)', () => {
    const a = render(<WelcomeBlueprint />).container.innerHTML
    const b = render(<WelcomeBlueprint />).container.innerHTML
    expect(a).toBe(b)
  })

  it('drops the scan line when motion is reduced', () => {
    const on = render(<WelcomeBlueprint />)
    expect(on.container.querySelector('.mo-bp-scan')).not.toBeNull()
    const off = render(<WelcomeBlueprint reducedMotion />)
    expect(off.container.querySelector('.mo-bp-scan')).toBeNull()
  })

  it('keeps red to a few tiny accents', () => {
    const { container } = render(<WelcomeBlueprint />)
    const red = container.querySelectorAll('rect[fill="#d6332b"]').length
    expect(red).toBeGreaterThanOrEqual(1)
    expect(red).toBeLessThanOrEqual(4)
  })
})
