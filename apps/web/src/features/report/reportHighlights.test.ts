import { describe, expect, it } from 'vitest'

import type { ReportSectionV3 } from '@/types'

import { reportHighlights } from './reportHighlights'

function conclusion(markdown: string, key: ReportSectionV3['key'] = 'conclusion') {
  const section: ReportSectionV3 = {
    key,
    title: '结论',
    markdown,
    primary_artifact_type: 'decision_memo',
    claims: [],
    evidence_ids: [],
    warnings: [],
  }
  return { sections: [section] }
}

describe('reportHighlights', () => {
  it('takes the first three list items and drops markers', () => {
    expect(reportHighlights(conclusion('- 要点一 [E01]\n- **要点二**\n* `要点三`\n- 要点四'))).toEqual([
      '要点一',
      '要点二',
      '要点三',
    ])
  })

  it('splits a paragraph into sentences when there is no list', () => {
    expect(reportHighlights(conclusion('## 结论\n\n第一句。第二句！第三句？第四句.'))).toEqual([
      '第一句',
      '第二句',
      '第三句',
    ])
  })

  it('truncates a long item', () => {
    const long = `1. ${'甲'.repeat(90)}`
    expect(reportHighlights(conclusion(long))).toEqual([`${'甲'.repeat(80)}…`])
  })

  it('returns nothing when the conclusion is missing or empty', () => {
    expect(reportHighlights(conclusion('- 不会被取', 'problem_framing'))).toEqual([])
    expect(reportHighlights(conclusion('   '))).toEqual([])
  })

  it('keeps decimals such as 53.9% inside one highlight', () => {
    const snapshot = { sections: [{ key: 'conclusion', markdown: '## 结论\n\nYOLOv8x 的 AP 为 53\\.9%。速度另测。' }] } as never
    expect(reportHighlights(snapshot)).toEqual(['YOLOv8x 的 AP 为 53.9%', '速度另测'])
  })
})
