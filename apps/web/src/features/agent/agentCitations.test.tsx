import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { SafeMarkdown } from '@/components/common/SafeMarkdown'

import { agentCitations, type SourceCitationInfo } from './agentCitations'

function renderCitations(markdown: string, evidenceIds: string[] = [], sources?: SourceCitationInfo) {
  const { decorate, titles } = agentCitations(evidenceIds, sources)
  return render(<SafeMarkdown markdown={markdown} decorate={decorate} citationTitles={titles} readable />)
}

describe('agentCitations', () => {
  it('rewrites [E01] into clickable cite hrefs', () => {
    renderCitations('结论见 [E01]，补充见 [E02]。', ['ev-a', 'ev-b'])
    expect(screen.getByRole('link', { name: /证据 1/ })).toHaveAttribute('href', '#cite-agent-1')
    expect(screen.getByRole('link', { name: /证据 2/ })).toHaveAttribute('href', '#cite-agent-2')
    expect(agentCitations(['ev-a']).evidenceByHref['#cite-agent-1']).toBe('ev-a')
  })

  it('appends a cite strip when evidence ids exist without inline refs', () => {
    const { container } = renderCitations('这是没有编号的回答。', ['ev-a'])
    expect(container).toHaveTextContent('依据：1')
    expect(screen.getByRole('link', { name: /证据 1/ })).toHaveAttribute('href', '#cite-agent-1')
  })

  it('marks 推断 for visibility', () => {
    renderCitations('此处为「推断」。')
    expect(screen.getByText('「推断」').tagName).toBe('STRONG')
  })

  it('renders a deleted source citation as 来源已删除 instead of a link', () => {
    const { container } = renderCitations('见 [S2.1] 与 [S3.1]', [], {
      titleByPrefix: { S3: 'new' },
      deletedByPrefix: { S2: 'old' },
    })
    expect(container).toHaveTextContent('〔S2.1 · 来源已删除〕')
    expect(screen.getByRole('link')).toHaveAttribute('href', '#cite-src-S3.1')
  })

  it('highlights pending claims once', () => {
    const { container } = renderCitations('结论（待核实）。另一个结论**（待核实）**。')
    expect(container.querySelectorAll('strong')).toHaveLength(2)
    expect(container.querySelector('strong strong')).toBeNull()
  })

  it('labels paper citations with their page', () => {
    renderCitations('范围是 5–48 [S3.12]，见 [S1.2]', [], {
      titleByPrefix: { S1: 'notes', S3: 'HNSW' },
      pageByRef: { 'S3.12': 5 },
    })
    expect(screen.getByRole('link', { name: 'S3.12·p5' })).toHaveAttribute('href', '#cite-src-S3.12')
    expect(screen.getByRole('link', { name: 'S1.2' })).toHaveAttribute('href', '#cite-src-S1.2')
  })
})
