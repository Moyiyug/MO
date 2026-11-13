import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { agentCitations } from '@/features/agent/agentCitations'

import { SafeMarkdown } from './SafeMarkdown'

describe('SafeMarkdown CJK emphasis', () => {
  it('renders bold next to CJK punctuation instead of literal asterisks', () => {
    const { container } = render(
      <SafeMarkdown markdown="凡片段缺失实现的环节，均标注「推断」。另见**“关键”**与**（可选）**说明。" decorate={agentCitations([]).decorate} />,
    )
    const bold = [...container.querySelectorAll('strong')].map((node) => node.textContent)
    expect(bold).toEqual(['「推断」', '“关键”', '（可选）'])
    expect(container.textContent).not.toContain('**')
  })
})
