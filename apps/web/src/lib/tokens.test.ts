import { describe, expect, it } from 'vitest'

import css from '../index.css?raw'

const body = css.match(/body\s*\{[^}]*\}/s)?.[0] ?? ''

describe('visual tokens', () => {
  it('body has no grid background', () => {
    expect(body).not.toMatch(/linear-gradient/)
    expect(body).not.toMatch(/3\.5rem/)
  })
  it('defines text scale with 12px minimum', () => {
    expect(css).toMatch(/--mo-text-xs:\s*0\.75rem/)
    expect(css).toMatch(/--mo-text-reading:\s*1rem/)
  })
  it('keeps ornament tokens', () => { expect(css).toMatch(/--mo-ornament-blue:/) })
  it('flattens the task workspace background', () => {
    const block = css.match(/\.mo-task-workspace\s*\{[^}]*\}/)?.[0] ?? ''
    expect(block).toMatch(/background:\s*var\(--mo-paper\)/)
    expect(block).not.toMatch(/linear-gradient/)
  })
})
