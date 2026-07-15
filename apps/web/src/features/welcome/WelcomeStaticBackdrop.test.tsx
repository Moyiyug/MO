import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { WelcomeArtwork } from './welcomeArtwork'
import { WelcomeStaticBackdrop } from './WelcomeStaticBackdrop'

const artwork: WelcomeArtwork = {
  chapters: [
    '/problem.webp',
    '/evidence.webp',
    '/control.webp',
    '/version.webp',
  ],
  paperGrain: '/grain.webp',
  fragmentMask: '/mask.webp',
}

describe('WelcomeStaticBackdrop', () => {
  it('renders only the active chapter plus low-opacity texture assets', () => {
    const { container } = render(
      <WelcomeStaticBackdrop activeChapter={2} artwork={artwork} />,
    )
    const images = [...container.querySelectorAll('img')]

    expect(images).toHaveLength(3)
    expect(images.map((image) => image.getAttribute('src'))).toEqual([
      '/grain.webp',
      '/control.webp',
      '/mask.webp',
    ])
    expect(images.every((image) => image.getAttribute('alt') === '')).toBe(true)
    expect(images.every((image) => image.getAttribute('aria-hidden') === 'true')).toBe(
      true,
    )
  })

  it('keeps the procedural CSS fallback when artwork is absent', () => {
    const { container } = render(
      <WelcomeStaticBackdrop
        artwork={{
          chapters: [null, null, null, null],
          paperGrain: null,
          fragmentMask: null,
        }}
      />,
    )

    expect(container.querySelectorAll('img')).toHaveLength(0)
    expect(container.querySelector('[data-testid="welcome-static-backdrop"]')).toBe(
      container.firstElementChild,
    )
  })
})
