import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import type { ReportResponse } from '@/types/report'

import { ReportNavigationPanel } from './ReportNavigationPanel'
import { ReportReaderOverview } from './ReportReaderOverview'
import {
  getReportViewMode,
  sectionDataPath,
  sectionPath,
} from './reportViewUtils'

const report = {
  executive_summary: '报告摘要',
  pending_warnings: [],
  sections: [
    {
      key: 'decision/path',
      title: '决策路径',
      claims: [],
    },
  ],
} as unknown as ReportResponse

describe('canonical report routing helpers', () => {
  it('derives the only reachable report modes from the section route param', () => {
    expect(getReportViewMode()).toBe('reader-summary')
    expect(getReportViewMode('decision/path')).toBe('reader-section')
  })

  it('encodes canonical section and artifact destinations through routePaths', () => {
    expect(sectionPath('task/1', 'decision/path')).toBe(
      '/tasks/task%2F1/report/decision%2Fpath',
    )
    expect(sectionDataPath('task/1', 'decision/path')).toBe(
      '/tasks/task%2F1/artifacts',
    )
  })
})

describe('active report navigation', () => {
  it('renders only canonical destinations from the report navigation panel', () => {
    render(
      <MemoryRouter>
        <ReportNavigationPanel
          taskId="task/1"
          report={report}
          viewMode="data-overview"
        />
      </MemoryRouter>,
    )

    expect(screen.getByRole('link', { name: '阅读概要' })).toHaveAttribute(
      'href',
      '/tasks/task%2F1/report',
    )
    expect(screen.getByRole('link', { name: '完整阅读' })).toHaveAttribute(
      'href',
      '/tasks/task%2F1/report',
    )
    expect(screen.getByRole('link', { name: '数据视图' })).toHaveAttribute(
      'href',
      '/tasks/task%2F1/artifacts',
    )
    expect(screen.getByRole('link', { name: '证据附录' })).toHaveAttribute(
      'href',
      '/tasks/task%2F1/evidence',
    )
    expect(screen.getByRole('link', { name: '1. 决策路径' })).toHaveAttribute(
      'href',
      '/tasks/task%2F1/report/decision%2Fpath',
    )
    expect(screen.getByRole('link', { name: '数据' })).toHaveAttribute(
      'href',
      '/tasks/task%2F1/artifacts',
    )
  })

  it('renders canonical reading-entry destinations from the overview', () => {
    render(
      <MemoryRouter>
        <ReportReaderOverview
          taskId="task/1"
          report={report}
          repoCount={1}
          pendingCount={0}
          weakClaimCount={0}
        />
      </MemoryRouter>,
    )

    expect(screen.getByRole('link', { name: /完整阅读/ })).toHaveAttribute(
      'href',
      '/tasks/task%2F1/report',
    )
    expect(screen.getByRole('link', { name: '决策路径' })).toHaveAttribute(
      'href',
      '/tasks/task%2F1/report/decision%2Fpath',
    )
    expect(screen.getByRole('link', { name: /数据视图/ })).toHaveAttribute(
      'href',
      '/tasks/task%2F1/artifacts',
    )
    expect(screen.getByRole('link', { name: /证据附录/ })).toHaveAttribute(
      'href',
      '/tasks/task%2F1/evidence',
    )
  })
})
