import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { cardText, stripPlaceholders } from './cardText'

describe('cardText', () => {
  it('strips stored placeholder prefixes but keeps the quote', () => {
    expect(stripPlaceholders('见原文：[Abstract] &gt; SGD optimizer adapted')).toBe('SGD optimizer adapted')
    expect(stripPlaceholders('（含具体数字，请看下方原文） &gt; It also explains')).toBe('It also explains')
    expect(stripPlaceholders('见原文：[Abstract]')).toBe('')
    expect(stripPlaceholders('普通句子 见原文')).toBe('普通句子 见原文')
  })
  it('renders backticks as inline code', () => {
    const { container } = render(<p>{cardText('调用 `build_targets` 生成目标')}</p>)
    expect(container.querySelector('code')?.textContent).toBe('build_targets')
    expect(container.textContent).not.toContain('`')
  })
})
