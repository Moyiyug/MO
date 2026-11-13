import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { SafeMarkdown } from '../SafeMarkdown'

const cite = (ref: string) => `[${ref}](#cite-src-${ref})`

describe('readable markdown', () => {
  it('keeps each citation run beside the text it supports', () => {
    const { container } = render(
      <SafeMarkdown readable markdown={`插入先查表。${cite('S1.2')}再分配层级。${cite('S1.3')}、${cite('S1.4')}最后返回。${cite('S1.2')}`} />,
    )
    const p = container.querySelector('p')!
    expect(p.textContent).toBe('插入先查表。S1.2再分配层级。S1.3S1.4最后返回。S1.2')
    expect([...p.querySelectorAll('.mo-cite-group')].map((group) => group.textContent)).toEqual(['S1.2', 'S1.3S1.4', 'S1.2'])
  })

  it('highlights an identifier only on first mention, and at most one per paragraph', () => {
    const { container } = render(<SafeMarkdown readable markdown={'`addPoint` 调用 `getRandomLevel`，随后 `addPoint` 返回。\n\n再看 `getRandomLevel` 与 `addPoint`。'} />)
    const codes = [...container.querySelectorAll('code')]
    expect(codes.map((c) => c.className)).toEqual(['mo-icode', 'mo-code-repeat', 'mo-code-repeat', 'mo-icode', 'mo-code-repeat'])
  })

  it('opens and closes the extra citations from the keyboard', async () => {
    const onCitationClick = vi.fn()
    render(<SafeMarkdown readable onCitationClick={onCitationClick} markdown={'结论。[1](#cite-1)[2](#cite-2)[3](#cite-3)[4](#cite-4)'} />)
    expect(screen.queryByRole('link', { name: '3' })).toBeNull()
    const more = screen.getByRole('button', { name: '另 2 处' })
    more.focus()
    const user = userEvent.setup()
    await user.keyboard('{Enter}{Tab}{Tab}{Enter}')
    expect(onCitationClick.mock.calls[0]?.[0]).toBe('#cite-4')
    expect(more).toHaveAttribute('aria-expanded', 'true')
    await user.keyboard('{Escape}')
    expect(more).toHaveFocus()
    expect(screen.queryByRole('link', { name: '4' })).toBeNull()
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

  it('offers wrapping based on rendered overflow and copies code exactly in either mode', async () => {
    const clientWidth = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(280)
    const scrollWidth = vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(408)
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText')
    const code = '  ' + 'x'.repeat(48) + '  \n\n  y  '
    try {
      const view = render(<SafeMarkdown readable markdown={'```\n' + code + '\n```'} />)
      const wrap = screen.getByRole('button', { name: '自动换行' })
      fireEvent.click(wrap)
      expect(wrap).toHaveAttribute('aria-pressed', 'true')
      expect(view.container.querySelector('.mo-codebox.is-wrap')).not.toBeNull()
      await user.click(screen.getByRole('button', { name: '复制代码' }))
      expect(writeText).toHaveBeenCalledWith(code)
      fireEvent.click(wrap)
      await user.click(screen.getByRole('button', { name: '复制代码' }))
      expect(writeText).toHaveBeenLastCalledWith(code)
      expect(writeText).toHaveBeenCalledTimes(2)
    } finally {
      clientWidth.mockRestore()
      scrollWidth.mockRestore()
      writeText.mockRestore()
    }
  })

  it('only confirms copying the current code when a stream updates the block', async () => {
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText')
    const markdown = (code: string) => `\`\`\`text\n${code}\n\`\`\``
    try {
      const view = render(<SafeMarkdown markdown={markdown('first')} />)
      const copy = screen.getByRole('button', { name: '复制代码' })
      await user.click(copy)
      expect(copy).toHaveTextContent('已复制')
      view.rerender(<SafeMarkdown markdown={markdown('first and second')} />)
      expect(copy).toHaveTextContent('复制代码')
      expect(copy).toHaveFocus()
      await user.keyboard('{Enter}')
      expect(writeText).toHaveBeenLastCalledWith('first and second')
      expect(copy).toHaveTextContent('已复制')
    } finally {
      writeText.mockRestore()
    }
  })

  it('keeps the newest copy result when clipboard writes settle out of order', async () => {
    const user = userEvent.setup()
    let rejectFirst!: (error: Error) => void
    const writeText = vi.spyOn(navigator.clipboard, 'writeText')
      .mockImplementationOnce(() => new Promise<void>((_, reject) => { rejectFirst = reject }))
      .mockRejectedValueOnce(new Error('clipboard permission denied'))
      .mockResolvedValueOnce(undefined)
    try {
      render(<SafeMarkdown markdown={'```\nexample\n```'} />)
      const copy = screen.getByRole('button', { name: '复制代码' })
      await user.click(copy)
      await user.click(copy)
      expect(await screen.findByText('复制失败，请选中代码手动复制。')).toBeVisible()
      await user.click(copy)
      expect(await screen.findByText('已复制')).toBeVisible()
      await act(async () => rejectFirst(new Error('first attempt failed late')))
      expect(copy).toHaveTextContent('已复制')
    } finally {
      writeText.mockRestore()
    }
  })

  it('non-readable markdown keeps chips in place but glues each to its preceding character', () => {
    const { container } = render(<SafeMarkdown markdown={`甲乙 ${cite('S1')}${cite('S2')} 丙丁 ${cite('S3')}`} />)
    expect(container.querySelector('.mo-cite-group')).toBeNull()
    expect(container.querySelector('.mo-read')).toBeNull()
    const attaches = [...container.querySelectorAll('.mo-cite-attach')]
    expect(attaches.map((node) => [node.firstChild?.textContent, node.querySelectorAll('a').length])).toEqual([['乙', 2], ['丁', 1]])
  })
})
