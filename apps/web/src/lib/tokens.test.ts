import { describe, expect, it } from 'vitest'

import css from '../index.css?raw'
import m3 from '../styles/m3.css?raw'

const body = css.match(/body\s*\{[^}]*\}/s)?.[0] ?? ''

describe('visual tokens', () => {
  it('welcome hero wordmark uses the blue token', () => {
    const block = css.match(/\.mo-welcome-hero h1\s*\{[^}]*\}/)?.[0] ?? ''
    expect(block).toMatch(/color:\s*var\(--mo-(blueprint-blue|cobalt)\)/)
  })
  it('brand link stays blue on the welcome page (no ink background when current)', () => {
    const block = css.match(/\.mo-brand-link\[aria-current='page'\]\s*\{[^}]*\}/)?.[0] ?? ''
    expect(block).toMatch(/--mo-(blueprint-blue|cobalt)/)
    expect(block).not.toMatch(/var\(--mo-ink\)/)
  })
  it('task stages are M3 tabs: the viewed stage gets an underline indicator, no filled or clipped stage', () => {
    expect(m3).toMatch(/\.m3-tab\[aria-current\]::after\s*\{[^}]*height:\s*3px/)
    expect(css).not.toMatch(/mo-task-stage-link\[data-stage-progress='current'\]/)
    expect(css).not.toMatch(/mo-task-context-plane/)
  })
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
