import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CHAPTER_POSES } from './chapterPose'
import WelcomeBlueprint from './WelcomeBlueprint'
import { WelcomeBackdropArt, WelcomeFigure } from './WelcomeFigure'

describe('chapter poses', () => {
  it('open the wings, raise the hand and fill the flow as chapters advance', () => {
    const p = [0, 1, 2, 3].map((i) => CHAPTER_POSES[i as 0 | 1 | 2 | 3])
    for (let i = 1; i < 4; i += 1) {
      expect(p[i].wingDroop).toBeLessThan(p[i - 1].wingDroop)
      expect(p[i].hand.y).toBeLessThan(p[i - 1].hand.y)
      expect(p[i].ridgeMirror).toBeGreaterThan(p[i - 1].ridgeMirror)
      expect(p[i].flowDone).toBeGreaterThan(p[i - 1].flowDone)
      expect(p[i].ringScale).toBeGreaterThan(p[i - 1].ringScale)
    }
    expect(p[0].hand.opacity).toBe(0)
    expect(p[1].hand.opacity).toBe(1)
    expect(p[0].flowDone).toBe(1)
    expect(p[3].flowDone).toBe(5)
    // 衬底主色在钴蓝与黑之间切换
    expect(p[0].plate.cobalt).toBeGreaterThan(p[0].plate.ink)
    expect(p[3].plate.ink).toBeGreaterThan(p[3].plate.cobalt)
  })
})

describe('WelcomeFigure', () => {
  it('renders the raster angel as three clipped parts plus the hand, and no line-art SVG', () => {
    const { container, getByTestId } = render(<svg><WelcomeFigure activeChapter={0} /></svg>)
    expect(getByTestId('fig-angel')).not.toBeNull()
    expect(getByTestId('fig-hand')).not.toBeNull()
    expect(container.querySelectorAll('image[data-wing]')).toHaveLength(3)
    expect(container.querySelectorAll('[data-row]')).toHaveLength(0)
    expect(container.querySelectorAll('ellipse')).toHaveLength(0)
  })

  it('changes pose with the chapter', () => {
    const a = render(<svg><WelcomeFigure activeChapter={0} /></svg>).container.innerHTML
    const b = render(<svg><WelcomeFigure activeChapter={3} /></svg>).container.innerHTML
    expect(a).not.toBe(b)
    const c = render(<svg><WelcomeBackdropArt activeChapter={0} /></svg>).container.innerHTML
    const d = render(<svg><WelcomeBackdropArt activeChapter={2} /></svg>).container.innerHTML
    expect(c).not.toBe(d)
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
