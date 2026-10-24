import { describe, expect, it } from 'vitest'
import { displayTitle, RECENT_N, STAGE_ZH } from './proposalDisplay'
import type { ProposalSummary } from '@/types/proposal'

const base = (over: Partial<ProposalSummary> = {}): ProposalSummary => ({
  id: '1',
  conversation_id: 'c',
  title: '',
  seed: '',
  stage: 'intake',
  depth: 'fast',
  direction: null,
  task_count: 0,
  updated_at: '2026-10-24T00:00:00Z',
  ...over,
})

describe('proposalDisplay', () => {
  it('RECENT_N is 4', () => expect(RECENT_N).toBe(4))
  it('maps intake stage', () => expect(STAGE_ZH.intake).toBe('起点'))
  it('prefers non-开题 title', () => {
    expect(displayTitle(base({ title: '检索增强', seed: 'seed' }))).toBe('检索增强')
  })
  it('falls back to truncated seed when title is 开题前缀', () => {
    // Must be >42 chars so truncation (slice 0,42 + …) is exercised
    const seed = '小模型靠检索能否追上大模型的问答效果以及更多说明文字用来把长度撑过四十二个字符额外补充'
    expect(seed.length).toBeGreaterThan(42)
    const title = displayTitle(base({ title: '开题：x', seed }))
    expect(title.startsWith('小模型')).toBe(true)
    expect(title.endsWith('…')).toBe(true)
    expect(title).toBe(`${seed.slice(0, 42)}…`)
  })
})
