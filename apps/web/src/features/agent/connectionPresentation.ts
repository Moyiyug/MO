import { MOError } from '@/api/client'

import { safeBusinessText } from './toolPresentation'

export type AgentConnectionPresentation = {
  kind: 'configuration' | 'offline' | 'api'
  title: string
  description: string
  canRetry: boolean
}

export function getAgentConnectionPresentation(
  error: unknown,
  configured: boolean,
): AgentConnectionPresentation {
  if (!configured) {
    return {
      kind: 'configuration',
      title: 'Agent 服务尚未配置',
      description: '请先完成前端 API 配置，再重新打开工作台。',
      canRetry: false,
    }
  }

  if (error instanceof MOError) {
    const safeResolution = safeBusinessText(
      error.resolution || error.nextAction,
      '服务返回错误，请稍后重试。',
    )
    return {
      kind: 'api',
      title: 'Agent 服务暂不可用',
      description: safeResolution,
      canRetry: error.retryable !== false,
    }
  }

  return {
    kind: 'offline',
    title: 'Agent 服务未连接',
    description: '请确认 Agent 服务正在运行，然后重试连接。',
    canRetry: true,
  }
}
