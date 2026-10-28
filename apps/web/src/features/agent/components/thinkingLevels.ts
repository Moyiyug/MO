import type { ThinkingChoice } from '@/types/notebook'

/** Levels follow dsh's DeepSeek adapter (off / low / high / max) plus MO's per-skill "auto". */
export const THINKING_OPTIONS: { id: ThinkingChoice; label: string; hint: string }[] = [
  { id: 'auto', label: '自动', hint: '按任务类型选择：日常问答不思考，研究设计等深度任务用高强度思考' },
  { id: 'off', label: '关闭', hint: '不思考，最快，适合简单问题' },
  { id: 'low', label: '低', hint: '少量思考，适合常规或在意速度的问题' },
  { id: 'high', label: '高', hint: '多数难题的平衡选择' },
  { id: 'max', label: '最高', hint: '最难、质量优先的问题，耗时和费用最高' },
]

export const STORAGE_KEY = 'mo.thinking.default'

export function thinkingLabel(id: ThinkingChoice | undefined): string {
  return THINKING_OPTIONS.find((option) => option.id === (id ?? 'auto'))?.label ?? '自动'
}

export function rememberedThinking(): ThinkingChoice | null {
  try {
    const value = globalThis.localStorage?.getItem(STORAGE_KEY)
    return THINKING_OPTIONS.some((option) => option.id === value) ? (value as ThinkingChoice) : null
  } catch {
    return null
  }
}
