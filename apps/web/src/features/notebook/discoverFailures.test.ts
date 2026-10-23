import { describe, expect, it } from 'vitest'

import { summarizeFailures } from './discoverFailures'

describe('summarizeFailures', () => {
  it('groups paper and repo failures with distinct reasons', () => {
    const picked = [
      { kind: 'paper' as const, add_ref: 'p1' },
      { kind: 'paper' as const, add_ref: 'p2' },
      { kind: 'repo' as const, add_ref: 'r1' },
    ]
    const text = summarizeFailures(0, [
      { ref: 'p1', error: 'URL_FAKE_IP_BLOCKED', detail: '论文下载失败：fake-ip' },
      { ref: 'p2', error: 'URL_FAKE_IP_BLOCKED', detail: '论文下载失败：fake-ip' },
      { ref: 'r1', error: 'REPO_URL_BLOCKED', detail: 'GitHub 被拦' },
    ], picked)
    expect(text).toBe('加入 0 个，3 个失败 · 论文 2 个：论文下载失败：fake-ip · 仓库 1 个：GitHub 被拦')
  })
})
