import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CHAPTER_POSES } from './chapterPose'
import WelcomeBlueprint from './WelcomeBlueprint'
import { WelcomeFigure } from './WelcomeFigure'

describe('chapter poses', () => {
  it('open the wings, raise the hand and fill the flow as chapters advance', () => {
    const p = [0, 1, 2, 3].map((i) => CHAPTER_POSES[i as 0 | 1 | 2 | 3])
    for (let i = 1; i < 4; i += 1) {
      expect(p[i].wingDroop).toBeLessThan(p[i - 1].wingDroop)
      expect(p[i].hand.y).toBeLessThan(p[i - 1].hand.y)
      expect(p[i].nodeFill).toBeGreaterThan(p[i - 1].nodeFill)
      expect(p[i].flowDone).toBeGreaterThan(p[i - 1].flowDone)
      expect(p[i].ringScale).toBeGreaterThan(p[i - 1].ringScale)
    }
    expect(p[0].flowDone).toBe(1)
    expect(p[3].flowDone).toBe(5)
  })
})

describe('WelcomeFigure', () => {
  it('renders angel, two layered wings and a hand', () => {
    const { container, getByTestId } = render(<svg><WelcomeFigure activeChapter={0} /></svg>)
    expect(getByTestId('fig-angel')).not.toBeNull()
    expect(getByTestId('fig-hand')).not.toBeNull()
    expect(container.querySelectorAll('[data-row="primary"]')).toHaveLength(2)
    expect(container.querySelectorAll('[data-row="covert"]')).toHaveLength(2)
  })

  it('changes pose with the chapter', () => {
    const a = render(<svg><WelcomeFigure activeChapter={0} /></svg>).container.innerHTML
    const b = render(<svg><WelcomeFigure activeChapter={3} /></svg>).container.innerHTML
    expect(a).not.toBe(b)
  })

  it('updates readout, flow progress and scroll marker in the blueprint', () => {
    const { getByTestId, container, rerender } = render(<WelcomeBlueprint activeChapter={0} chapterProgress={0} />)
    expect(getByTestId('bp-readout').textContent).toContain('CH 01')
    expect(container.querySelector('.mo-bp-mini')?.textContent).toContain('1 / 5')
    rerender(<WelcomeBlueprint activeChapter={3} chapterProgress={1} />)
    expect(getByTestId('bp-readout').textContent).toContain('CH 04')
    expect(container.querySelector('.mo-bp-mini')?.textContent).toContain('5 / 5')
    expect((getByTestId('bp-progress') as unknown as SVGElement).style.transform).toContain('620px')
  })

  it('has no bare pixel font sizes under 12', () => {
    const { container } = render(<WelcomeBlueprint />)
    for (const t of container.querySelectorAll('text')) {
      const fs = Number(t.getAttribute('font-size') ?? 12)
      expect(fs).toBeGreaterThanOrEqual(12)
    }
  })
})
