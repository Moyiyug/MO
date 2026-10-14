import { describe, expect, it } from 'vitest'
import { ingestFailureText } from './ingestFailure'

describe('ingestFailureText', () => {
  it('explains the content limit in plain words', () => {
    expect(ingestFailureText('INGEST_CONTENT_LIMIT')).toContain('仓库过大')
  })
  it('returns null for unknown or empty codes', () => {
    expect(ingestFailureText('SOMETHING_ELSE')).toBeNull()
    expect(ingestFailureText(null)).toBeNull()
  })
})

import { repoSkipText } from './ingestFailure'
describe('repoSkipText', () => {
  it('explains an approved repo that failed ingest', () => {
    expect(repoSkipText('ingest:WORKER_RESULT_INVALID')).toContain('没有成功导入')
    expect(repoSkipText('ingest:WORKER_RESULT_INVALID')).toContain('原因')
    expect(repoSkipText('snapshot_missing')).toContain('没有成功导入')
  })
})
