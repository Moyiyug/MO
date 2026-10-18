import { describe, expect, it } from 'vitest'

import { confidenceDots, confidenceOf } from './confidence'

describe('confidenceOf', () => {
  it('maps the four strengths onto high, medium, and low', () => {
    expect(confidenceOf('strong')).toBe('high')
    expect(confidenceOf('medium')).toBe('medium')
    expect(confidenceOf('weak')).toBe('low')
    expect(confidenceOf('missing')).toBe('low')
    expect(confidenceDots('high')).toBe(3)
    expect(confidenceDots('medium')).toBe(2)
    expect(confidenceDots('low')).toBe(1)
  })
})
