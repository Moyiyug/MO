import { describe, expect, it } from 'vitest'

import { MOError } from '@/api/client'

import { getAgentConnectionPresentation } from './connectionPresentation'

describe('getAgentConnectionPresentation', () => {
  it('distinguishes missing configuration from an unreachable configured service', () => {
    expect(getAgentConnectionPresentation(new TypeError('Failed to fetch'), false)).toEqual({
      kind: 'configuration',
      title: 'Agent 服务尚未配置',
      description: '请先完成前端 API 配置，再重新打开工作台。',
      canRetry: false,
    })
    expect(getAgentConnectionPresentation(new TypeError('Failed to fetch'), true)).toEqual({
      kind: 'offline',
      title: 'Agent 服务未连接',
      description: '请确认 Agent 服务正在运行，然后重试连接。',
      canRetry: true,
    })
  })

  it('uses only safe typed recovery fields', () => {
    const presentation = getAgentConnectionPresentation(
      new MOError(503, 'service_unavailable', 'token=secret at D:\\private', {
        resolution: '稍后重试',
        retryable: true,
      }),
      true,
    )

    expect(presentation).toEqual({
      kind: 'api',
      title: 'Agent 服务暂不可用',
      description: '稍后重试',
      canRetry: true,
    })
    expect(JSON.stringify(presentation)).not.toContain('secret')
    expect(JSON.stringify(presentation)).not.toContain('D:\\private')
  })

  it('replaces unsafe typed recovery fields with fixed copy', () => {
    const presentation = getAgentConnectionPresentation(
      new MOError(503, 'service_unavailable', 'ordinary detail', {
        resolution: 'Open C:\\private\\token.txt with token=secret',
        retryable: true,
      }),
      true,
    )

    expect(presentation.description).toBe('服务返回错误，请稍后重试。')
    expect(JSON.stringify(presentation)).not.toMatch(/private|token=|secret/i)
  })
})
