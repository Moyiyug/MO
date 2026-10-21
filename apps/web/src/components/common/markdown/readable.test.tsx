import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { SafeMarkdown } from '../SafeMarkdown'

const cite = (ref: string) => `[${ref}](#cite-src-${ref})`

describe('readable markdown', () => {
  it('groups citation chips at the end of the paragraph, dropping separators', () => {
    const { container } = render(
      <SafeMarkdown readable markdown={`插入先查表 ${cite('S1.2')}，再分配层级 ${cite('S1.3')}、${cite('S1.4')}。`} />,
    )
    const p = container.querySelector('p')!
    const group = p.querySelector('.mo-cite-group')!
    expect(group.querySelectorAll('a')).toHaveLength(3)
    // glued to the last character so the chips never wrap onto their own line
    const attach = p.lastElementChild!
    expect(attach).toHaveClass('mo-cite-attach')
    expect(attach.firstChild?.textContent).toBe('。')
    expect(attach.lastElementChild).toBe(group)
    expect(p.textContent).toContain('插入先查表，再分配层级。')
    expect(p.textContent).not.toContain('、')
  })

  it('highlights an identifier only on first mention, and at most one per paragraph', () => {
    const { container } = render(<SafeMarkdown readable markdown={'`addPoint` 调用 `getRandomLevel`，随后 `addPoint` 返回。\n\n再看 `getRandomLevel` 与 `addPoint`。'} />)
    const codes = [...container.querySelectorAll('code')]
    expect(codes.map((c) => c.className)).toEqual(['mo-icode', 'mo-code-repeat', 'mo-code-repeat', 'mo-icode', 'mo-code-repeat'])
  })

  it('folds citations beyond two behind a ··· chip', () => {
    const { container } = render(<SafeMarkdown readable markdown={'结论。[1](#cite-1)[2](#cite-2)[3](#cite-3)[4](#cite-4)'} />)
    const group = container.querySelector('.mo-cite-group')!
    expect(group.querySelectorAll('a')).toHaveLength(4)
    expect(group.querySelectorAll('.mo-cite-extra')).toHaveLength(2)
    expect(group.querySelector('.mo-cite-more')).toHaveTextContent('···')
  })

  it('answer mode keeps the conclusion + 3 points and folds the rest', () => {
    const md = ['结论：插入分三步。', '', '- 一', '- 二', '- 三', '- 四', '- 五', '', '更多细节段落，'.repeat(12), '', '### 代码', '', '```', 'x = 1', '```'].join('\n')
    const { container } = render(<SafeMarkdown readable={{ disclosure: 'answer' }} markdown={md} />)
    const root = container.firstElementChild!
    expect(root.querySelector(':scope > p')).toHaveClass('mo-lead')
    expect(root.querySelectorAll(':scope > ul > li')).toHaveLength(3)
    const details = root.querySelector('details.mo-more')!
    expect(details.querySelector('summary')).toHaveTextContent('展开详情')
    expect(details.querySelectorAll('li')).toHaveLength(2)
    expect(details.querySelector('h3')).toHaveTextContent('代码')
    expect(details.querySelector('pre')).not.toBeNull()
  })

  it('does not fold a short answer', () => {
    const { container } = render(<SafeMarkdown readable={{ disclosure: 'answer' }} markdown={'很短的回答。\n\n补一句。'} />)
    expect(container.querySelector('details')).toBeNull()
  })

  it('document mode folds per section; h3 keeps only its lead', () => {
    const md = [
      '## 机制',
      '',
      '一句话结论。',
      '',
      '- a',
      '- b',
      '',
      '### 分层',
      '',
      '分层的结论。',
      '',
      '- **代码在哪**：很长的说明'.padEnd(120, '。'),
      '- **论文依据**：说明',
    ].join('\n')
    const { container } = render(<SafeMarkdown readable={{ disclosure: 'document' }} markdown={md} />)
    const root = container.firstElementChild!
    const folds = root.querySelectorAll(':scope > details.mo-more')
    expect(folds).toHaveLength(1)
    expect(root.querySelectorAll(':scope > ul > li')).toHaveLength(2)
    expect(folds[0].querySelectorAll('li')).toHaveLength(2)
    expect(root.querySelector(':scope > p.mo-lead')).toHaveTextContent('一句话结论。')
  })

  it('offers a wrap toggle only for long code lines', () => {
    const long = 'x'.repeat(100)
    render(<SafeMarkdown readable markdown={'```\n' + long + '\n```\n\n```\nshort\n```'} />)
    const toggles = screen.getAllByRole('button', { name: '自动换行' })
    expect(toggles).toHaveLength(1)
    fireEvent.click(toggles[0])
    expect(screen.getByRole('button', { name: '不换行' })).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('.mo-codebox.is-wrap')).not.toBeNull()
  })

  it('non-readable markdown keeps chips in place but glues each to its preceding character', () => {
    const { container } = render(<SafeMarkdown markdown={`甲乙 ${cite('S1')}${cite('S2')} 丙丁 ${cite('S3')}`} />)
    expect(container.querySelector('.mo-cite-group')).toBeNull()
    expect(container.querySelector('.mo-read')).toBeNull()
    const attaches = [...container.querySelectorAll('.mo-cite-attach')]
    expect(attaches.map((node) => [node.firstChild?.textContent, node.querySelectorAll('a').length])).toEqual([['乙', 2], ['丁', 1]])
  })
})
