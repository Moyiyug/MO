import { describe, expect, it } from 'vitest'

import type { ReportEvidenceIndexItem, ReportSectionV3 } from '@/types'

import { citationTitles, markdownWithCitations, sectionCitations } from './reportCitations'

const section = {
  key: 'method_comparison',
  title: '方法对比',
  markdown: 'annoy 是树索引[E03][E04]。hnswlib 是图索引[E01][E04]。孤立编号[E09]。\n\n[查看 7 条依据](/tasks/t/evidence?section=method_comparison)\n',
  primary_artifact_type: 'method_assessment',
  claims: [],
  evidence_ids: ['a', 'b', 'c', 'd'],
  warnings: [],
  cited_evidence: [
    { ref: 'E01', evidence_id: 'a' },
    { ref: 'E03', evidence_id: 'c' },
    { ref: 'E04', evidence_id: 'd' },
  ],
} as unknown as ReportSectionV3

const index = new Map([
  ['c', { evidence_id: 'c', source_title: 'spotify/annoy', excerpt: 'Annoy uses random projection trees' } as ReportEvidenceIndexItem],
])

describe('report citations', () => {
  it('numbers only refs that the chapter actually cites, in reading order', () => {
    const citations = sectionCitations(section, index)
    expect(citations.map((item) => [item.ref, item.number, item.evidenceId])).toEqual([
      ['E03', 1, 'c'], ['E04', 2, 'd'], ['E01', 3, 'a'],
    ])
  })

  it('turns refs into superscript links, drops unknown refs and the old evidence-count line', () => {
    const citations = sectionCitations(section, index)
    const md = markdownWithCitations(section.markdown, citations)
    expect(md).toContain('树索引[1](#cite-method_comparison-E03)[2](#cite-method_comparison-E04)')
    expect(md).not.toContain('[E09]')
    expect(md).not.toContain('查看 7 条依据')
    expect(citationTitles(citations)['#cite-method_comparison-E03']).toContain('spotify/annoy')
  })
})
