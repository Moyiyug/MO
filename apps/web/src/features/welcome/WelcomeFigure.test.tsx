import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CHAPTER_POSES } from './chapterPose'
import { HEX_ARRAY_ORIGIN, hexArrayDegrees, hexArrayScale } from './hexArrayGeometry'
import WelcomeBlueprint from './WelcomeBlueprint'
import { WelcomeBackdropArt, WelcomeFigure } from './WelcomeFigure'

describe('chapter poses', () => {
  it('open the wings, raise the hand and fill the flow as chapters advance', () => {
    const p = [0, 1, 2, 3].map((i) => CHAPTER_POSES[i as 0 | 1 | 2 | 3])
    for (let i = 1; i < 4; i += 1) {
      expect(p[i].shardOpen).toBeGreaterThan(p[i - 1].shardOpen)
      expect(p[i].hand.y).toBeLessThan(p[i - 1].hand.y)
      expect(p[i].ridgeMirror).toBeGreaterThan(p[i - 1].ridgeMirror)
      expect(p[i].flowDone).toBeGreaterThan(p[i - 1].flowDone)
      expect(p[i].ringScale).toBeGreaterThan(p[i - 1].ringScale)
    }
    for (let i = 1; i < 4; i += 1) expect(p[i].nodeFill).toBeGreaterThan(p[i - 1].nodeFill)
    expect(p[0].nodeFill).toBe(0)
    expect(p[3].nodeFill).toBe(1)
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
  it('renders the geometric centre art (hex array, blades, prism) and the hand, no angel', () => {
    const { container, getByTestId } = render(<svg><WelcomeFigure activeChapter={0} /></svg>)
    expect(getByTestId('hex-array').querySelectorAll('polygon')).toHaveLength(10)
    expect(container.querySelectorAll('[data-blade]')).toHaveLength(8)
    expect(getByTestId('prism')).not.toBeNull()
    expect(getByTestId('fig-hand')).not.toBeNull()
    expect(getByTestId('hand-node')).not.toBeNull()
    expect(container.querySelectorAll('image[data-wing]')).toHaveLength(0)
  })

  it('rotates the hex array as one group around the shared centre', () => {
    const view = render(<svg><WelcomeFigure activeChapter={0} /></svg>)

    for (const chapter of [0, 1, 2, 3] as const) {
      view.rerender(<svg><WelcomeFigure activeChapter={chapter} /></svg>)
      const pose = CHAPTER_POSES[chapter]
      const array = view.getByTestId('hex-array')
      const style = array.getAttribute('style') ?? ''

      expect(style).toContain('transform-box: fill-box')
      expect(style).toContain(`transform-origin: ${HEX_ARRAY_ORIGIN.x}% ${HEX_ARRAY_ORIGIN.y}%`)
      expect(array.style.transform).toContain(`rotate(${hexArrayDegrees(pose.nodeTurn)}deg)`)
      expect(array.style.transform).toContain(`scale(${hexArrayScale(pose.shardOpen)})`)
      expect(view.getByTestId('prism').style.transform).toBe(`translate(0px, ${-pose.shardLift}px)`)

      for (const polygon of array.querySelectorAll('polygon')) {
        const placed = polygon.getAttribute('transform') ?? ''
        expect(placed).toMatch(/^translate\(/)
        expect(placed).not.toMatch(/rotate|scale/i)
        expect((polygon as SVGElement).style.transform).toBe('')
        expect(polygon.classList.contains('mo-fig-move')).toBe(false)
        expect(polygon.classList.contains('mo-fig-fade')).toBe(true)
      }
    }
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
