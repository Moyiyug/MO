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
