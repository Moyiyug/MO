import { describe, expect, it } from 'vitest'

import {
  resolveWelcomeArtwork,
  WELCOME_ARTWORK_MANIFEST,
  WELCOME_ASSET_BASE_NAMES,
} from './welcomeArtwork'

describe('Welcome artwork contract', () => {
  it('keeps the six reserved base names exact and ordered', () => {
    expect(WELCOME_ASSET_BASE_NAMES).toEqual([
      'welcome-chapter-01-problem',
      'welcome-chapter-02-evidence',
      'welcome-chapter-03-control',
      'welcome-chapter-04-version',
      'welcome-paper-grain',
      'welcome-fragment-mask',
    ])
  })

  it('returns null for every optional asset when the module map is empty', () => {
    expect(resolveWelcomeArtwork({})).toEqual({
      chapters: [null, null, null, null],
      paperGrain: null,
      fragmentMask: null,
    })
  })

  it('maps injected URLs to the correct chapter with deterministic priority', () => {
    const artwork = resolveWelcomeArtwork({
      './assets/welcome-chapter-01-problem.png': '/problem.png',
      './assets/welcome-chapter-01-problem.webp': '/problem.webp',
      './assets/welcome-chapter-02-evidence.jpg': '/evidence.jpg',
      './assets/welcome-chapter-02-evidence.png': '/evidence.png',
      './assets/welcome-chapter-03-control.jpeg': '/control.jpeg',
      './assets/welcome-chapter-03-control.png': '/control.png',
      './assets/welcome-chapter-04-version.webp': '/version.webp',
      './assets/welcome-paper-grain.jpeg': '/grain.jpeg',
      './assets/welcome-fragment-mask.png': '/mask.png',
    })

    expect(artwork).toEqual({
      chapters: [
        '/problem.webp',
        '/evidence.png',
        '/control.png',
        '/version.webp',
      ],
      paperGrain: '/grain.jpeg',
      fragmentMask: '/mask.png',
    })
  })

  it('ignores every chroma-key staging source', () => {
    const artwork = resolveWelcomeArtwork({
      './assets/welcome-chapter-01-problem-key.png': '/problem-key.png',
      './assets/welcome-fragment-mask-key.png': '/mask-key.png',
    })

    expect(artwork.chapters[0]).toBeNull()
    expect(artwork.fragmentMask).toBeNull()
  })

  it('contains no semantic display copy in the artwork manifest', () => {
    const manifest = JSON.stringify(WELCOME_ARTWORK_MANIFEST)

    expect(manifest).not.toMatch(
      /定义问题|追溯证据|受控执行|版本化结论|开始对话|研究任务/,
    )
    expect(WELCOME_ARTWORK_MANIFEST.every((item) => !('label' in item))).toBe(
      true,
    )
  })
})
