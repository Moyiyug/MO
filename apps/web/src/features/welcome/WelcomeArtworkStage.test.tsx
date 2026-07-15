import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { WelcomeArtworkStage } from './WelcomeArtworkStage'
import type { WelcomeArtwork } from './welcomeArtwork'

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

describe('WelcomeArtworkStage', () => {
  it('renders all delivered plates and makes the active chapter dominant', () => {
    const { container } = render(
      <WelcomeArtworkStage
        artwork={artwork}
        activeChapter={1}
        chapterProgress={0.34}
        reducedMotion={false}
      />,
    )

    expect(screen.getByTestId('welcome-artwork-stage')).toHaveAttribute(
      'aria-hidden',
      'true',
    )
    expect(screen.getAllByTestId('welcome-artwork-plate')).toHaveLength(4)

    const active = container.querySelector<HTMLImageElement>(
      '[data-testid="welcome-artwork-plate"][data-active="true"]',
    )
    expect(active).toHaveAttribute('src', '/evidence.webp')
    expect(active?.parentElement?.style.getPropertyValue('--mo-art-opacity')).toBe(
      '0.88',
    )
  })

  it('keeps every image decorative and omits unavailable slots', () => {
    const { container } = render(
      <WelcomeArtworkStage
        artwork={{
          chapters: ['/problem.webp', null, null, null],
          paperGrain: null,
          fragmentMask: '/mask.webp',
        }}
        activeChapter={0}
        chapterProgress={0}
        reducedMotion
      />,
    )

    const images = [...container.querySelectorAll('img')]
    expect(images).toHaveLength(2)
    expect(images.every((image) => image.getAttribute('alt') === '')).toBe(true)
    expect(
      images.every((image) => image.getAttribute('aria-hidden') === 'true'),
    ).toBe(true)
    expect(
      images.every((image) => image.getAttribute('draggable') === 'false'),
    ).toBe(true)
  })
})
