import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { CANONICAL_REPORT_SECTION_KEYS, type MechanismExplainer, type MechanismPath, type ReportSnapshot } from '@/types'

import { hnswLikeFigure } from '@/test/fixtures/mechanismFigure'

import { ReportArticle } from '../components/ReportArticle'
import { ReportSectionNav } from '../components/ReportSectionNav'
import { MechanismChapter } from './MechanismChapter'

function path(phase: MechanismPath['phase'], title: string): MechanismPath {
  return {
    path_id: `${phase}-${title}`,
    phase,
    title,
    entry: { path: 'entry.py', start_line: 1, end_line: 2, symbol: null, language: 'python' },
    steps: [],
    edges: [],
    analogy: null,
    uncovered: [],
  }
}

function mechanism(): MechanismExplainer {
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
        paths: [path('query', '沿图向下走'), path('build', '构建层级图')],
        params: [],
        highlights: [],
        misconceptions: [],
        coverage: { files_read: 1, functions_traced: 1, llm_calls: 0, cost_tokens: { prompt: 0, completion: 0 }, capped: false },
        status: 'ok',
        skip_reason: null,
      },
      {
        source_uri: 'https://example.com/annoy',
        repo_name: 'Annoy',
        snapshot_ref: null,
        languages: ['cpp'],
        binding_kind: 'pure_python',
        one_line: '随机投影树',
        signature_map: '',
        paths: [path('query', '进入随机树'), path('build', '建立随机树')],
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

function snapshot(value: MechanismExplainer | null): ReportSnapshot {
  return {
    id: 'snapshot-1',
    task_id: 'task-1',
    version: 1,
    schema_version: '1.0',
    report_template: 'method_selection',
    artifact_references: [],
    sections: CANONICAL_REPORT_SECTION_KEYS.map((key, index) => ({
      key,
      title: `章节 ${index + 1}`,
      markdown: `正文 ${index + 1}`,
      primary_artifact_type: 'decision_memo',
      evidence_ids: [],
      warnings: [],
      claims: [],
    })),
    markdown: '',
    pending_warnings: [],
    dependency_warnings: [],
    status: 'draft',
    quality_evaluation_id: null,
    provenance: { renderer_name: 'renderer', renderer_version: '1', source_fingerprint: 'safe', generation_reason: 'workflow', model_profile_id: null },
    created_at: '2026-10-13T00:00:00Z',
    confirmed_at: null,
    supersedes_id: null,
    reader_ready: true,
    mechanism: value,
  }
}

describe('MechanismChapter', () => {
  it('renders one column per repo and shows the binding badge', () => {
    const { container } = render(<MechanismChapter mechanism={mechanism()} />)

    const columns = container.querySelector('.mo-mech-columns')
    expect(columns).toHaveAttribute('data-cols', '2')
    expect(columns?.children).toHaveLength(2)
    expect(screen.getByText('pybind11')).toHaveClass('mo-mech-badge')
    expect(screen.getByText('pure_python')).toHaveClass('mo-mech-badge')
    expect(screen.getByRole('heading', { name: '它内部怎么运作' })).toBeInTheDocument()
    expect(screen.getByText('此版本报告没有流程图')).toBeInTheDocument()
  })

  it('shows a size note when the repo was trimmed to core code', () => {
    const m = mechanism()
    m.repos[0] = { ...m.repos[0], size_note: '仓库过大，仅分析核心代码（已略过 3 个文档、测试或第三方文件）' }
    render(<MechanismChapter mechanism={m} />)
    expect(screen.getByRole('note')).toHaveTextContent('仓库过大，仅分析核心代码')
  })

  it('says when a repo was not imported instead of dropping it silently', () => {
    const m = mechanism()
    m.repos[1] = { ...m.repos[1], status: 'skipped', skip_reason: 'snapshot_missing', paths: [] }
    render(<MechanismChapter mechanism={m} />)
    expect(screen.getByRole('note')).toHaveTextContent('这个仓库没有成功导入')
  })

  it('shows the phase figure and leaves an empty detail region under it', () => {
    const { container } = render(<MechanismChapter mechanism={mechanism()} figures={[hnswLikeFigure]} />)

    expect(container.querySelector('figcaption')).toHaveTextContent('图 4-1')
    expect(container.querySelector('#mech-detail-fig-4-1')).toHaveTextContent('点击图中任一步，查看讲解和代码位置')
    expect(screen.queryByText('此版本报告没有流程图')).not.toBeInTheDocument()
  })

  it('changes the visible path when the phase tab changes', async () => {
    render(<MechanismChapter mechanism={mechanism()} />)

    expect(screen.getByText('沿图向下走')).toBeInTheDocument()
    expect(screen.getByText('进入随机树')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('tab', { name: '建索引' }))

    expect(screen.getByText('构建层级图')).toBeInTheDocument()
    expect(screen.getByText('建立随机树')).toBeInTheDocument()
    expect(screen.queryByText('沿图向下走')).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: '建索引' })).toHaveAttribute('aria-selected', 'true')
  })

  it('renders nothing when mechanism is empty', () => {
    const { container } = render(<MechanismChapter mechanism={null} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('places the chapter after the third report section', () => {
    const { container } = render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot(mechanism())} /></MemoryRouter>)

    const third = container.querySelector('#report-section-research_landscape')
    const chapter = container.querySelector('#report-section-mechanism')
    const fourth = container.querySelector('#report-section-method_comparison')
    expect(third).toBeTruthy()
    expect(chapter).toBeTruthy()
    expect(fourth).toBeTruthy()
    expect(third?.compareDocumentPosition(chapter as Node)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(chapter?.compareDocumentPosition(fourth as Node)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
  })

  it('omits the chapter when the snapshot has no mechanism', () => {
    const { container } = render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={snapshot(null)} /></MemoryRouter>)
    expect(container.querySelector('#report-section-mechanism')).toBeNull()
  })

  it('hides 它内部怎么运作 in the nav when the report has no mechanism chapter', () => {
    render(<MemoryRouter><ReportSectionNav taskId="task-1" sections={snapshot(null).sections} version={1} article /></MemoryRouter>)
    expect(screen.queryAllByText(/它内部怎么运作/)).toHaveLength(0)
  })

  it('lists 它内部怎么运作 in the section nav after the third item', () => {
    const { container } = render(<MemoryRouter><ReportSectionNav taskId="task-1" sections={snapshot(null).sections} version={1} article hasMechanism /></MemoryRouter>)

    const desktop = container.querySelector('.mo-report-section-desktop')
    expect(desktop).toBeTruthy()
    const titles = [...desktop!.querySelectorAll('a')].map((link) => link.textContent?.replace(/\s+/g, '') ?? '')
    expect(titles[3]).toContain('它内部怎么运作')
    expect(within(desktop as HTMLElement).getByRole('link', { name: /它内部怎么运作/ })).toHaveAttribute('href', '#report-section-mechanism')
  })
})
