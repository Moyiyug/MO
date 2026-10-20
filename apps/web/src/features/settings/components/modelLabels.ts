import type { ModelCapabilitiesResponse, ModelProfilePublic } from '@/types'

/** Friendly Chinese names for backend capability routes; unknown keys fall back to the raw key. */
export const ROUTE_LABELS: Record<string, string> = {
  default: '默认',
  planning: '任务规划',
  reasoning: '分析推理',
  report: '报告写作',
  report_editor: '报告润色',
  report_outline: '报告大纲',
  report_section: '报告章节',
  report_grounding: '引用核对',
  report_pedagogy: '讲解改写',
  summarize: '摘要',
  classify: '分类',
  vision: '看图识别',
  embedding: '向量检索',
  chat: '对话',
  studio: 'Studio',
}

const ROLE_LABELS: Record<string, string> = {
  thinking: '思考',
  fast: '快速',
  vision: '看图',
  embedding: '向量化',
}

const PROVIDER_LABELS: Record<string, string> = {
  deepseek: 'DeepSeek',
  moonshot: 'Moonshot',
  dashscope: '阿里云百炼',
  openai: 'OpenAI',
}

export function providerLabel(provider: string): string {
  return PROVIDER_LABELS[provider] ?? provider
}

function isEmbedding(profile: ModelProfilePublic): boolean {
  return /embed/i.test(profile.id) || /embed/i.test(profile.model_name)
}

/** Human purpose label: from declared roles when present, otherwise derived from capabilities. */
export function profilePurpose(profile: ModelProfilePublic, data: ModelCapabilitiesResponse): string {
  const roles = Object.entries(data.roles ?? {})
    .filter(([, id]) => id === profile.id)
    .map(([role]) => ROLE_LABELS[role] ?? role)
  if (roles.length) return roles.join(' · ')
  if (isEmbedding(profile)) return /plus/i.test(profile.model_name) ? '向量化（增强）' : '向量化'
  if (profile.capabilities.vision) return profile.capabilities.video ? '看图与视频' : '看图'
  if (profile.capabilities.reasoning) return '深度推理'
  return '通用'
}

export function temperatureLabel(value: number | null): string | null {
  if (value === null) return null
  if (value <= 0.3) return '回答风格：严谨'
  if (value <= 0.7) return '回答风格：平衡'
  return '回答风格：发散'
}
