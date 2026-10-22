import { describe, expect, it } from 'vitest'

import { buildAgentCitationMap, linkSourceCitations, markInferences } from './agentCitations'

describe('agentCitations', () => {
  it('rewrites [E01] into clickable cite hrefs', () => {
    const map = buildAgentCitationMap('结论见 [E01]，补充见 [E02]。', ['ev-a', 'ev-b'])
    expect(map.markdown).toContain('[1](#cite-agent-1)')
    expect(map.markdown).toContain('[2](#cite-agent-2)')
    expect(map.evidenceByHref['#cite-agent-1']).toBe('ev-a')
  })

  it('appends a cite strip when evidence ids exist without inline refs', () => {
    const map = buildAgentCitationMap('这是没有编号的回答。', ['ev-a'])
    expect(map.markdown).toContain('依据：[1](#cite-agent-1)')
  })

  it('marks 推断 for visibility', () => {
    expect(markInferences('此处为「推断」。')).toContain('**「推断」**')
  })
})

describe('P1 citation states', () => {
  it('renders a deleted source citation as 来源已删除 instead of a link', () => {
    const out = linkSourceCitations('见 [S2.1] 与 [S3.1]', {
      titleByPrefix: { S3: 'new' },
      deletedByPrefix: { S2: 'old' },
    })
    expect(out.markdown).toContain('〔S2.1 · 来源已删除〕')
    expect(out.markdown).toContain('[S3.1](#cite-src-S3.1)')
  })

  it('highlights pending claims once', () => {
    expect(markInferences('结论（待核实）。')).toBe('结论**（待核实）**。')
    expect(markInferences('结论**（待核实）**。')).toBe('结论**（待核实）**。')
  })
})

describe('paper page chips', () => {
  it('labels paper citations with their page', () => {
    const out = linkSourceCitations('范围是 5–48 [S3.12]，见 [S1.2]', {
      titleByPrefix: { S1: 'notes', S3: 'HNSW' },
      pageByRef: { 'S3.12': 5 },
    })
    expect(out.markdown).toContain('[S3.12·p5](#cite-src-S3.12)')
    expect(out.markdown).toContain('[S1.2](#cite-src-S1.2)')
    expect(out.refByHref['#cite-src-S3.12']).toBe('S3.12')
  })
})
