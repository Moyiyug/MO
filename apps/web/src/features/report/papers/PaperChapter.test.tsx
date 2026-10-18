import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { CANONICAL_REPORT_SECTION_KEYS, type MechanismExplainer, type MechanismStep, type ReportSnapshot } from '@/types'
import { hnswLikeFigure } from '@/test/fixtures/mechanismFigure'

import { ReportArticle } from '../components/ReportArticle'
import { ReportSectionNav } from '../components/ReportSectionNav'
import { MechanismChapter } from '../mechanism/MechanismChapter'
import { PaperChapter } from './PaperChapter'
import { HIDDEN_METHOD, HIDDEN_NUMBER, samplePapers, skippedPapers } from './fixtures'
import { paperAnchorId } from './paperLabels'

function mechanism(): MechanismExplainer {
  return {
    schema_version: 'mechanism-v1',
    generated_at: null,
    alignments: [],
    repos: [{
      source_uri: 'https://github.com/nmslib/hnswlib',
      repo_name: 'hnswlib',
      snapshot_ref: null,
      languages: ['cpp'],
      binding_kind: 'pybind11',
      one_line: null,
      signature_map: '',
      paths: [],
      params: [],
      highlights: [],
      misconceptions: [],
      coverage: { files_read: 0, functions_traced: 0, llm_calls: 0, cost_tokens: { prompt: 0, completion: 0 }, capped: false },
      status: 'ok',
      skip_reason: null,
    }],
  }
}

function snapshot(papers: ReportSnapshot['papers'], withMechanism = false): ReportSnapshot {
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
    created_at: '2026-10-15T00:00:00Z',
    confirmed_at: null,
    supersedes_id: null,
    reader_ready: true,
    papers,
    mechanism: withMechanism ? mechanism() : null,
  }
}

describe('PaperChapter', () => {
  it('renders summary and cards in role order', () => {
    const { container } = render(<MemoryRouter>
      <>
        <ReportSectionNav taskId="task-1" sections={snapshot(samplePapers(), true).sections} version={1} article hasPapers hasMechanism />
        <ReportArticle taskId="task-1" snapshot={snapshot(samplePapers(), true)} />
      </>
    </MemoryRouter>)

    expect(screen.getByText(/本次找到 3 篇达标论文（原始论文 1 篇、综述 1 篇、基准评测 1 篇、应用案例 0 篇）/)).toBeInTheDocument()
    expect(screen.getByText('暂不可用：Semantic Scholar')).toBeInTheDocument()
    const chapter = container.querySelector('#report-section-papers')
    expect(chapter).toBeTruthy()
    const ids = [...chapter!.querySelectorAll('article')].map((node) => node.id)
    expect(ids).toEqual(['paper-arxiv-1603-09320', 'paper-doi-10-1145-survey', 'paper-arxiv-1807-05614'])
    const original = samplePapers().cards.find((card) => card.paper_key === 'arxiv:1603.09320')
    const reason = samplePapers().picks.find((pick) => pick.paper_key === 'arxiv:1603.09320')
    const title = within(chapter as HTMLElement).getByRole('link', { name: original?.title })
    expect(title).toHaveAttribute('href', 'https://arxiv.org/abs/1603.09320')
    expect(title).toHaveAttribute('target', '_blank')
    expect(title).toHaveAttribute('rel', 'noreferrer')
    expect(within(chapter as HTMLElement).getByText(`为什么选它：${reason?.reason}`)).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'recall@10' })).toBeInTheDocument()

    const third = container.querySelector('#report-section-research_landscape')
    const mech = container.querySelector('#report-section-mechanism')
    expect(third?.compareDocumentPosition(chapter as Node)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(chapter?.compareDocumentPosition(mech as Node)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)

    const desktop = container.querySelector('.mo-report-section-desktop')
    const titles = [...desktop!.querySelectorAll('a')].map((link) => link.textContent?.replace(/\s+/g, '') ?? '')
    expect(titles[3]).toContain('论文怎么说')
    expect(titles[4]).toContain('它内部怎么运作')
    expect(within(desktop as HTMLElement).getByRole('link', { name: /论文怎么说/ })).toHaveAttribute('href', '#report-section-papers')
  })

  it('hides unverified field text', () => {
    render(<PaperChapter papers={samplePapers()} />)
    expect(screen.queryByText(HIDDEN_METHOD)).not.toBeInTheDocument()
    expect(screen.queryByText(HIDDEN_NUMBER)).not.toBeInTheDocument()
    expect(screen.queryByText("未核对")).not.toBeInTheDocument()
    expect(screen.getByText('沿图保持长程连接')).toBeInTheDocument()
  })

  it('shows abstract-only badge', () => {
    const { container } = render(<PaperChapter papers={samplePapers()} />)
    const survey = container.querySelector('#paper-doi-10-1145-survey')
    const original = container.querySelector('#paper-arxiv-1603-09320')
    expect(survey).toHaveTextContent('只读到摘要')
    expect(original).not.toHaveTextContent('只读到摘要')
  })

  it('shows the verified abstract sentence, never a placeholder, when nothing was distilled', () => {
    const papers = samplePapers()
    const card = papers.cards[0]
    const quote = 'Hierarchical graphs are slow to scan across the whole index.'
    const patched = { ...papers, cards: [{ ...card, problem: { text: '', quote, section: 'Abstract', verified: true } }, ...papers.cards.slice(1)] }
    const { container } = render(<PaperChapter papers={patched} />)
    expect(container).toHaveTextContent(quote)
    expect(container).toHaveTextContent('（摘要）')
    expect(container).not.toHaveTextContent('见原文')
    expect(container).not.toHaveTextContent('请看下方原文')
  })

  it('hides stored placeholder text in distilled fields but keeps the quote', () => {
    const papers = samplePapers()
    const card = papers.cards[0]
    const quote = 'Hierarchical graphs are slow to scan across the whole index.'
    const patched = { ...papers, cards: [{ ...card, problem: { text: '见原文：[Abstract]', quote, section: 'Abstract', verified: true } }, ...papers.cards.slice(1)] }
    const { container } = render(<PaperChapter papers={patched} />)
    expect(container).toHaveTextContent(quote)
    expect(container).not.toHaveTextContent('见原文')
  })

  it('renders a bracketed [Abstract] section as 摘要', () => {
    const papers = samplePapers()
    const card = papers.cards[0]
    const quote = 'Hierarchical graphs are slow to scan across the whole index.'
    const patched = { ...papers, cards: [{ ...card, problem: { text: '', quote, section: '[Abstract]', verified: true } }, ...papers.cards.slice(1)] }
    const { container } = render(<PaperChapter papers={patched} />)
    expect(container).toHaveTextContent('（摘要）')
    expect(container).not.toHaveTextContent('[Abstract]')
  })

  it('does not call a source unavailable when its papers are shown', () => {
    const papers = samplePapers()
    const patched = { ...papers, source_status: { ...papers.source_status, arxiv: 'unavailable' as const } }
    render(<PaperChapter papers={patched} />)
    expect(screen.queryByText(/暂不可用：.*arXiv/)).not.toBeInTheDocument()
  })

  it('skipped shows one line', () => {
    const { container } = render(<PaperChapter papers={skippedPapers()} />)
    expect(screen.getByText('论文来源暂不可用，本次未做论文调研。')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: '论文怎么说' })).not.toBeInTheDocument()
    expect(container.querySelector('article')).toBeNull()
    expect(container.querySelectorAll('p')).toHaveLength(1)
  })

  it('absent papers renders nothing and no nav item', () => {
    const { container, unmount } = render(<MemoryRouter>
      <>
        <ReportSectionNav taskId="task-1" sections={snapshot(null).sections} version={1} article />
        <ReportArticle taskId="task-1" snapshot={snapshot(null)} />
      </>
    </MemoryRouter>)
    expect(container.querySelector('#report-section-papers')).toBeNull()
    expect(screen.queryByText(/论文怎么说/)).not.toBeInTheDocument()
    unmount()

    const omitted = snapshot(undefined)
    delete omitted.papers
    const next = render(<MemoryRouter>
      <>
        <ReportSectionNav taskId="task-1" sections={omitted.sections} version={1} article />
        <ReportArticle taskId="task-1" snapshot={omitted} />
      </>
    </MemoryRouter>)
    expect(next.container.querySelector('#report-section-papers')).toBeNull()
    expect(screen.queryByText(/论文怎么说/)).not.toBeInTheDocument()
  })

  it('quote toggle', async () => {
    render(<PaperChapter papers={samplePapers()} />)
    expect(screen.queryByText(/long-range links/)).not.toBeInTheDocument()
    await userEvent.click(screen.getAllByRole('button', { name: '原文' })[0])
    expect(screen.getByText(/long-range links/)).toBeInTheDocument()
    expect(screen.getByText(/sec-4\.2/)).toBeInTheDocument()
  })

  it('rejected list in details', () => {
    render(<PaperChapter papers={samplePapers()} />)
    const details = screen.getByText('没选的论文和原因').closest('details')
    expect(details).toBeTruthy()
    expect(details).toHaveTextContent('Predatory ANN Journal')
    expect(details).toHaveTextContent('发表渠道质量存疑')
    expect(details).toHaveTextContent('Withdrawn photo labeling note')
    expect(details).toHaveTextContent('已撤稿')
    expect(details).toHaveTextContent('Image classification with convolutional nets')
    expect(details).toHaveTextContent('和仓库主题无关')
  })

  it('reads papers copied onto provenance when the snapshot field is empty', () => {
    const value = snapshot(null)
    value.provenance = { ...value.provenance, usage_summary: { papers: samplePapers() } }
    render(<MemoryRouter><ReportArticle taskId="task-1" snapshot={value} /></MemoryRouter>)
    expect(screen.getByRole('heading', { name: '论文怎么说' })).toBeInTheDocument()
    const original = samplePapers().cards.find((card) => card.paper_key === 'arxiv:1603.09320')
    expect(screen.getByText(original?.title ?? '')).toBeInTheDocument()
  })

  it('step card shows paper link and scrolls', async () => {
    const title = 'Efficient and robust approximate nearest neighbor search'
    const quote = 'a navigable small world graph keeps long-range links beyond the local neighborhood of the entry'
    const papers = samplePapers()
    papers.cards = papers.cards.map((card) => card.paper_key === 'arxiv:1603.09320' ? { ...card, title } : card)
    papers.step_links = [{
      repo_url: 'https://github.com/nmslib/hnswlib',
      step_id: 'search',
      paper_key: 'arxiv:1603.09320',
      matched_terms: ['searchBaseLayer'],
      quote,
    }]
    const target = document.createElement('div')
    target.id = paperAnchorId('arxiv:1603.09320')
    target.scrollIntoView = vi.fn()
    document.body.appendChild(target)

    render(<MechanismChapter mechanism={mechanismWithStep()} figures={[hnswLikeFigure]} papers={papers} />)
    await userEvent.click(screen.getByRole('button', { name: '展开全部步骤' }))
    await userEvent.click(screen.getByRole('button', { name: `论文依据：${title.slice(0, 30)} — ${quote.slice(0, 80)}` }))

    expect(target.scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth' })
    target.remove()
  })
})

function mechanismWithStep(): MechanismExplainer {
  const step: MechanismStep = {
    step_id: 'search',
    order: 1,
    phase: 'query',
    title: '沿图搜索',
    what: '向下走到更近的点',
    inputs: [],
    outputs: [],
    why: '',
    params: [],
    locations: [],
    evidence_ids: [],
    status: 'confirmed',
    note: null,
  }
  const base = mechanism()
  base.repos[0] = {
    ...base.repos[0],
    paths: [{
      path_id: 'query-search',
      phase: 'query',
      title: '查询',
      entry: { path: 'hnswalg.h', start_line: 1, end_line: 2, symbol: null, language: 'cpp' },
      steps: [step],
      edges: [],
      analogy: null,
      uncovered: [],
    }],
  }
  return base
}
