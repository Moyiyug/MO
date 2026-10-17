import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { ReportEvidenceIndexItem } from '@/types'

import { EvidenceCard } from './EvidenceCard'

function item(extra: Partial<ReportEvidenceIndexItem> = {}): ReportEvidenceIndexItem {
  return {
    reader_ref: 'E3',
    evidence_id: 'ev-hidden-9f3c2a1b0e4d',
    source_title: '原始实验记录',
    source_type: 'paper',
    source_uri: 'https://example.com/paper',
    locator: '第 4 节',
    strength: 'medium',
    relationship: 'support',
    excerpt: '模型在保留集上的误差下降。',
    captured_at: '2026-10-17T00:00:00Z',
    affected_section_keys: ['conclusion'],
    affected_claim_ids: [],
    artifact_references: [],
    artifact_provenance: [],
    also_used_in_report_versions: [],
    ...extra,
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('EvidenceCard', () => {
  it('hides the evidence id and copies it from the icon button', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const card = item()
    render(<EvidenceCard item={card} />)

    expect(screen.queryByText(card.evidence_id)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '复制引用 ID' }))
    expect(writeText).toHaveBeenCalledWith(card.evidence_id)
  })

  it('shows medium confidence as 中', () => {
    render(<EvidenceCard item={item({ strength: 'medium' })} />)
    expect(screen.getByText('置信度：中')).toBeInTheDocument()
  })

  it('shows the role and coverage labels only when they are provided', () => {
    const { rerender } = render(<EvidenceCard item={item()} />)
    expect(screen.queryByText('原始论文')).not.toBeInTheDocument()
    expect(screen.queryByText('仅摘要')).not.toBeInTheDocument()
    expect(screen.queryByText('已读全文')).not.toBeInTheDocument()

    rerender(<EvidenceCard item={item()} roleLabel="原始论文" coverage="abstract" />)
    expect(screen.getByText('原始论文')).toBeInTheDocument()
    expect(screen.getByText('仅摘要')).toBeInTheDocument()
  })

  it('expands an excerpt that is longer than the limit', async () => {
    const excerpt = `开头。${'后文'.repeat(120)}结尾。`
    render(<EvidenceCard item={item({ excerpt })} maxExcerptChars={200} />)

    expect(screen.queryByText(excerpt)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '展开' }))
    expect(screen.getByText(excerpt)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '收起' })).toHaveAttribute('aria-expanded', 'true')
  })

  it('labels a contradiction against the conclusion', () => {
    render(<EvidenceCard item={item({ relationship: 'contradiction' })} />)
    expect(screen.getByText('与结论冲突')).toBeInTheDocument()
  })
})
