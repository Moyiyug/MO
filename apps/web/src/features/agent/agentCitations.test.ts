import { describe, expect, it } from 'vitest'

import { buildAgentCitationMap, markInferences } from './agentCitations'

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
