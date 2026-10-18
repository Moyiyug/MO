import { describe, expect, it } from 'vitest'

import { approvalCopyFor } from './approvalCopy'

describe('approvalCopyFor', () => {
  it('returns the Chinese explanation for a known code', () => {
    const copy = approvalCopyFor('INDEX_EXPANSION_APPROVAL_REQUIRED')
    expect(copy.title).toBe('这个仓库比较大，需要你确认')
    expect(copy.approveLabel).toBe('继续建立索引')
    expect(copy.why).toContain('时间预算')
  })

  it('uses a human raw reason when the code is unknown', () => {
    expect(approvalCopyFor('OTHER', '请确认是否继续').why).toBe('请确认是否继续')
  })

  it('leaves why empty when the raw reason is itself a machine code', () => {
    expect(approvalCopyFor('OTHER', 'NOT_A_KNOWN_CODE').why).toBe('')
  })
})
