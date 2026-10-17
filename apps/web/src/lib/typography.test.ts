import { describe, expect, it } from 'vitest'

import html from '../../index.html?raw'
import css from '../index.css?raw'

describe('typography contract', () => {
  it('declares a CJK-friendly sans stack', () => {
    expect(css).toMatch(/--mo-font-sans:[^;]*"PingFang SC"[^;]*"Microsoft YaHei"/)
  })
  it('applies it to body', () => {
    expect(css).toMatch(/body\s*\{[^}]*font-family:\s*var\(--mo-font-sans\)/s)
  })
  it('uses zh-CN lang', () => { expect(html).toContain('<html lang="zh-CN">') })
  it('has no web font imports', () => {
    expect(css).not.toMatch(/@import\s+url\(|fonts\.googleapis/)
  })
})
