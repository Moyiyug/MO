import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { CANONICAL_REPORT_SECTION_KEYS, type ReportConclusionStatus, type ReportSnapshot } from '@/types'
import styles from '@/index.css?raw'

import { ReportArticle } from './ReportArticle'
import { ReportArticleHeader } from './ReportArticleHeader'

function report(status: ReportConclusionStatus): ReportSnapshot {
  return {
    id: 'snapshot-7', task_id: 'task-1', version: 7, schema_version: '1.0', report_template: 'method_selection', artifact_references: [],
    sections: CANONICAL_REPORT_SECTION_KEYS.map((key, index) => ({
      key, title: `章节 ${index + 1}`, markdown: index === 0 ? '<script>unsafe()</script>\n\n安全的正文。' : `正文 ${index + 1}`,
      primary_artifact_type: 'decision_memo', evidence_ids: index === 0 ? ['evidence-secret-id'] : [], warnings: [],
      claims: index === 0 ? [{ id: 'claim-secret-id', claim: '结构化论断不应重复到正文。', label: 'inference', confidence: 0.8, evidence_ids: ['evidence-secret-id'], requires_user_review: false }] : [],
    })),
    markdown: '', pending_warnings: ['缺少直接实验。'], dependency_warnings: [], status: 'draft', quality_evaluation_id: null,
    provenance: { renderer_name: 'renderer', renderer_version: '1', source_fingerprint: 'safe', generation_reason: 'workflow', model_profile_id: null },
    created_at: '2026-07-29T00:00:00Z', confirmed_at: null, supersedes_id: null, reader_ready: true, narrative_workflow_version: 'reader-v1', conclusion_status: status, reading_time_minutes: 9, output_language: 'zh',
  }
}

describe('ReportArticle', () => {
  it('hides support tokens on a v2 snapshot and keeps claim labels', () => {
    const snapshot = report('conditional')
    snapshot.reader_contract_version = 'reader-support-v2'
    snapshot.sections[1].markdown = '正文使用 support-secret-token。'
    render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot} /></MemoryRouter>)

    expect(screen.queryByText(/support-secret-token/)).not.toBeInTheDocument()
    expect(screen.getAllByText('来源、计划与缺口').length).toBeGreaterThan(0)
    expect(screen.getByText('推断')).toBeInTheDocument()
  })

  it('lists gap counts before the compatibility notice when publication has gaps', () => {
    const snapshot = report('conditional')
    snapshot.reader_ready = false
    snapshot.publication_level = 'reader_ready_with_gaps'
    snapshot.gap_summary = {
      ledger_version: 'ledger-v1',
      claims: 4,
      supported: 1,
      contradicted: 2,
      insufficient: 1,
      critical_not_supported: 0,
      unverified_links: 0,
      ledger_level: 'reader_ready_with_gaps',
    }
    const { container } = render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot} /></MemoryRouter>)

    const gaps = container.querySelector('.mo-report-gaps')
    const compatibility = container.querySelector('.mo-report-compatibility')
    expect(gaps).toBeInTheDocument()
    expect(compatibility).toBeInTheDocument()
    expect(gaps?.compareDocumentPosition(compatibility as Node)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(screen.getByText('相互冲突的论断：2')).toBeInTheDocument()
    expect(screen.getByText('证据不足的论断：1')).toBeInTheDocument()
    expect(screen.getByText('这是旧版报告快照，仍可阅读，但尚未经过读者版叙事校验。')).toBeInTheDocument()
  })

  it('lists ledger gaps by section and links to the existing section review', () => {
    const snapshot = report('conditional')
    snapshot.publication_level = 'reader_ready_with_gaps'
    snapshot.gap_summary = {
      ledger_version: 'ledger-v1',
      claims: 4,
      supported: 1,
      contradicted: 1,
      insufficient: 1,
      critical_not_supported: 0,
      unverified_links: 0,
      ledger_level: 'reader_ready_with_gaps',
      gaps: [
        { claim_key: 'problem_framing:1', section_key: 'problem_framing', sentence_id: '1', verdict: 'insufficient' },
        { claim_key: 'problem_framing:2', section_key: 'problem_framing', sentence_id: '2', verdict: 'contradicted' },
      ],
    }
    render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot} /></MemoryRouter>)

    expect(screen.getByText('章节 2：相互冲突 1，证据不足 1')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '补研究' })).toHaveAttribute('href', '/tasks/task-1/report/problem_framing')
  })

  it('renders canonical narrative safely and uses reader-friendly exact evidence links', () => {
    const snapshot = report('insufficient')
    const { container } = render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot} evidenceIndex={[{
      reader_ref: 'E01', evidence_id: 'evidence-secret-id', source_title: '原始实验论文', source_type: 'paper', source_uri: 'https://example.com', locator: null, strength: 'strong', relationship: 'gap', excerpt: '', captured_at: '', affected_section_keys: ['conclusion'], affected_claim_ids: ['claim-secret-id'], artifact_references: [], artifact_provenance: [], also_used_in_report_versions: [],
    }]} /></MemoryRouter>)

    expect(container.querySelector('.mo-report-article')).toHaveClass('mo-report-article')
    expect(screen.getByText('安全的正文。')).toBeInTheDocument()
    expect(document.querySelector('script')).toBeNull()
    expect(screen.queryByText('结构化论断不应重复到正文。')).not.toBeInTheDocument()
    expect(screen.queryByText('evidence-secret-id')).not.toBeInTheDocument()
    expect(screen.queryByText('claim-secret-id')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: '证据 E01 · 原始实验论文' })).toHaveAttribute('href', '/tasks/task-1/evidence?reportVersion=7&section=conclusion&evidence=evidence-secret-id&claim=claim-secret-id&relationship=gap')
    expect(screen.getByText('为什么目前不能下最终结论')).toBeInTheDocument()
    expect(screen.getByText('缺少直接实验。')).toBeInTheDocument()
    expect(styles).toContain('.mo-report-article {')
    expect(styles).toContain('max-width: 46rem;')
    expect(styles).toContain('overflow-wrap: anywhere;')
  })

  it('renders a comparison table inside a horizontal scroll container', () => {
    const snapshot = report('conditional')
    snapshot.sections[3].markdown = [
      '导语',
      '',
      '| 方法 | 核心思路 |',
      '| --- | --- |',
      '| 方法A | 检索后生成 ⚠ 不可直接比较 |',
    ].join('\n')
    const { container } = render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot} /></MemoryRouter>)

    const table = container.querySelector('table')
    expect(table).toBeInTheDocument()
    expect(table?.parentElement).toHaveClass('overflow-x-auto')
    expect(table?.querySelector('td')).toHaveClass('min-w-[8rem]', 'align-top')
    expect(screen.getByText(/⚠ 不可直接比较/)).toBeInTheDocument()
  })

  it.each([
    ['supported', '结论有充分支持'],
    ['conditional', '结论需附条件理解'],
    ['insufficient', '证据不足，暂不能形成最终结论'],
  ] as const)('explains the %s conclusion status in reader language', (status, copy) => {
    const snapshot = report(status)
    render(<ReportArticleHeader snapshot={snapshot} sectionCount={8} />)

    expect(screen.getByText(copy)).toBeInTheDocument()
    expect(screen.getByText(/研究范围：方法选择/)).toBeInTheDocument()
    expect(screen.getByText('预计阅读 9 分钟')).toBeInTheDocument()
  })
})
