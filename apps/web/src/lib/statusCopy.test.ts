import { describe, expect, it } from 'vitest'

import {
  FALLBACK_ISSUE_COPY,
  QUALITY_ISSUE_COPY,
  isRawCode,
  issueCopyFor,
  readableIssueMessage,
} from './statusCopy'

const NEXT_KINDS = ['open_artifact', 'open_evidence', 'recheck', 'view_section', 'none']

describe('statusCopy', () => {
  it('keeps every mapped issue in plain Chinese with a known next step', () => {
    for (const copy of Object.values(QUALITY_ISSUE_COPY)) {
      for (const text of [copy.title, copy.impact, copy.next]) {
        expect(text).not.toMatch(/[A-Z_]{6,}/)
        expect(text.length).toBeLessThanOrEqual(60)
      }
      expect(NEXT_KINDS).toContain(copy.nextKind)
    }
    expect(QUALITY_ISSUE_COPY.REPRODUCTION_RUN_LOG_REQUIRED.title).toBe('缺少复现运行记录')
  })

  it('falls back without showing an unknown code', () => {
    const copy = issueCopyFor('NO_SUCH')
    expect(copy).toEqual(FALLBACK_ISSUE_COPY)
    expect(`${copy.title}${copy.impact}${copy.next}`).not.toContain('NO_SUCH')
    expect(copy.title).not.toMatch(/[A-Z_]{6,}/)
  })

  it('detects raw codes and prefers a readable sentence', () => {
    expect(isRawCode('REPRODUCTION_RUN_LOG_REQUIRED')).toBe(true)
    expect(isRawCode('缺少日志')).toBe(false)
    expect(isRawCode('Not a code')).toBe(false)
    expect(readableIssueMessage('X', 'SOME_RAW_CODE')).toBe(FALLBACK_ISSUE_COPY.impact)
    expect(readableIssueMessage('X', '正常句子')).toBe('正常句子')
  })
})
