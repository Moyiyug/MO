import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ProposalClothReveal } from './ProposalClothReveal'

describe('ProposalClothReveal', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('mounts with cloth overlay and data-reveal', () => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockReturnValue({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }),
    )
    const { container } = render(
      <ProposalClothReveal>
        <p>内容</p>
      </ProposalClothReveal>,
    )
    const root = container.querySelector('.mo-pr-cloth-root')
    expect(root).toBeTruthy()
    expect(root?.getAttribute('data-reveal')).toBe('cloth')
    expect(root?.getAttribute('data-phase')).toMatch(/cover|open|done/)
    expect(container.querySelector('.mo-pr-cloth') || root?.getAttribute('data-phase') === 'done').toBeTruthy()
    expect(screen.getByText('内容')).toBeTruthy()
  })

  it('skips cloth when prefers-reduced-motion', async () => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockImplementation((q: string) => ({
        matches: String(q).includes('prefers-reduced-motion'),
        media: q,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      })),
    )
    const { container } = render(
      <ProposalClothReveal>
        <p>静音</p>
      </ProposalClothReveal>,
    )
    await waitFor(() => {
      expect(container.querySelector('.mo-pr-cloth-root')?.getAttribute('data-phase')).toBe('done')
    })
    expect(container.querySelector('.mo-pr-cloth')).toBeNull()
  })
})
