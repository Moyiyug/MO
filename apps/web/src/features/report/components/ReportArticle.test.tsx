import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { hnswLikeFigure } from '@/test/fixtures/mechanismFigure'
import { CANONICAL_REPORT_SECTION_KEYS, type MechanismExplainer, type ReportConclusionStatus, type ReportSnapshot } from '@/types'

import { ReportArticle } from './ReportArticle'
import { ReportArticleHeader } from './ReportArticleHeader'
import { ReportSectionNav } from './ReportSectionNav'

function mechanismWithStep(): MechanismExplainer {
  return {
    schema_version: 'mechanism-v1',
    generated_at: null,
    alignments: [],
    repos: [
      {
        source_uri: 'https://example.com/hnswlib',
        repo_name: 'hnswlib',
        snapshot_ref: null,
        languages: ['cpp'],
        binding_kind: 'pybind11',
        one_line: '分层可导航小世界图',
        signature_map: '',
        paths: [{
          path_id: 'query-search',
          phase: 'query',
          title: '沿图向下走',
          entry: { path: 'hnswlib/hnswalg.h', start_line: 1, end_line: 2, symbol: null, language: 'cpp' },
          steps: [{
            step_id: 'h1',
            order: 1,
            phase: 'query',
            title: '选择入口层',
            what: '从入口层开始。',
            inputs: ['查询向量'],
            outputs: ['入口点'],
            why: '先缩小搜索范围。',
            params: [],
            locations: [{ path: 'hnswlib/hnswalg.h', start_line: 245, end_line: 301, symbol: 'search', language: 'cpp' }],
            evidence_ids: ['ev-mech'],
            status: 'confirmed',
            note: null,
          }],
          edges: [],
          analogy: null,
          uncovered: [],
        }],
        params: [],
        highlights: [],
        misconceptions: [],
        coverage: { files_read: 1, functions_traced: 1, llm_calls: 0, cost_tokens: { prompt: 0, completion: 0 }, capped: false },
        status: 'ok',
        skip_reason: null,
      },
    ],
  }
}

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
  it('links supplemental chapters from a section reader to the exact report version', () => {
    render(<MemoryRouter><ReportSectionNav taskId="task-1" sections={report('supported').sections} version={7} selectedKey="conclusion" hasPapers hasMechanism /></MemoryRouter>)
    expect(screen.getByRole('link', { name: '专题论文怎么说' })).toHaveAttribute('href', '/tasks/task-1/report?version=7#report-section-papers')
    expect(screen.getByRole('link', { name: '专题它内部怎么运作' })).toHaveAttribute('href', '/tasks/task-1/report?version=7#report-section-mechanism')
  })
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

  it('keeps every ledger gap reachable in one summary with exact versioned section links', async () => {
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

    await userEvent.click(screen.getByText('缺口与限制'))
    expect(screen.getAllByRole('link', { name: '章节 2' })).toHaveLength(2)
    for (const link of screen.getAllByRole('link', { name: '章节 2' })) expect(link).toHaveAttribute('href', '/tasks/task-1/report/problem_framing?version=7')
    expect(screen.getByText(/论断 problem_framing:1/)).toBeVisible()
    expect(screen.getByText(/论断 problem_framing:2/)).toBeVisible()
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
    expect(screen.queryByRole('link', { name: /查看本节证据/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: '证据 E01 · 原始实验论文' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '本节 1 条依据 ›' })).toBeInTheDocument()
    expect(screen.getByText('缺口与限制')).toBeInTheDocument()
    expect(screen.getByText('缺少直接实验。')).toBeInTheDocument()
  })

  it('opens cited evidence from the marker and keeps a single section row', async () => {
    const snapshot = report('conditional')
    snapshot.sections[0].markdown = '结论见 [E01]。'
    snapshot.sections[0].cited_evidence = [{ ref: 'E01', evidence_id: 'evidence-secret-id' }]
    const onOpenEvidence = vi.fn()
    render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot} onOpenEvidence={onOpenEvidence} /></MemoryRouter>)

    expect(screen.queryByRole('link', { name: /查看本节证据/ })).not.toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: '本节 1 条依据 ›' })).toHaveLength(1)

    await userEvent.click(screen.getByRole('link', { name: /引用 1/ }))
    expect(onOpenEvidence).toHaveBeenCalledTimes(1)
    const opened = onOpenEvidence.mock.calls[0][0] as { activeAnchor: string; rows: unknown[] }
    expect(opened.activeAnchor.startsWith('cite-')).toBe(true)
    expect(opened.rows).toHaveLength(1)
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
    const tableRegion = screen.getByRole('region', { name: '表格' })
    expect(tableRegion).toContainElement(table)
    expect(tableRegion).toHaveAttribute('tabindex', '0')
    expect(tableRegion).toHaveClass('mo-md-table-wrap')
    expect(table?.querySelector('td')).toHaveClass('min-w-[5.5rem]', 'align-top')
    expect(screen.getByText(/⚠ 不可直接比较/)).toBeInTheDocument()
  })

  it('shows the code excerpt from the loaded evidence map when a mechanism step expands', async () => {
    const snapshot = report('conditional')
    const value = mechanismWithStep()
    snapshot.mechanism = value
    snapshot.mechanism_figures = [hnswLikeFigure]
    render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot} evidenceIndex={[{
      reader_ref: 'E12', evidence_id: 'ev-mech', source_title: '训练实现', source_type: 'repo_file', source_uri: 'https://example.com/hnswlib', locator: null, strength: 'strong', relationship: 'support', excerpt: 'void searchBaseLayer() {\n  return nearest;\n}', captured_at: '', affected_section_keys: ['research_landscape'], affected_claim_ids: [], artifact_references: [], artifact_provenance: [], also_used_in_report_versions: [],
    }]} /></MemoryRouter>)

    await userEvent.click(screen.getByRole('button', { name: '第 1 步：选择入口层（已确认）' }))
    await userEvent.click(screen.getByRole('button', { name: '展开' }))

    expect(screen.getByText(/searchBaseLayer/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '[E12]' })).toHaveAttribute('href', '/tasks/task-1/evidence?reportVersion=7&section=research_landscape&evidence=ev-mech&relationship=support')
  })

  it('does not render a chapter the backend folded and hid (P1/P3)', () => {
    const snapshot = report('conditional')
    snapshot.sections = snapshot.sections.map((section, index) => (index === 5 ? { ...section, hidden: true } : section))
    render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot} /></MemoryRouter>)
    expect(screen.queryByText('正文 6')).not.toBeInTheDocument()
    expect(screen.getByText('正文 5')).toBeInTheDocument()
  })

  it('does not label the whole corpus (135 ids) as this section\'s evidence', () => {
    const snapshot = report('conditional')
    snapshot.sections = snapshot.sections.map((section) => ({ ...section, evidence_ids: Array.from({ length: 135 }, (_, i) => `ev-${i}`), claims: [] }))
    render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot} /></MemoryRouter>)
    expect(screen.queryByRole('button', { name: /本节 135 条依据/ })).not.toBeInTheDocument()
  })

  it('export button is not rendered by ReportArticleHeader', () => {
    render(<ReportArticleHeader snapshot={report('supported')} sectionCount={8} />)
    expect(screen.queryByRole('button', { name: /导出/ })).not.toBeInTheDocument()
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
