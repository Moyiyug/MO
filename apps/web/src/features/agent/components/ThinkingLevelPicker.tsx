import { Check, Lightbulb } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { useNotebookSettings, usePatchNotebookSettings, useSettingsWrite } from '@/api/notebooks'
import type { ThinkingChoice } from '@/types/notebook'

/** Levels follow dsh's DeepSeek adapter (off / low / high / max) plus MO's per-skill "auto". */
export const THINKING_OPTIONS: { id: ThinkingChoice; label: string; hint: string }[] = [
  { id: 'auto', label: '自动', hint: '按任务类型选择：日常问答不思考，研究设计等深度任务用高强度思考' },
  { id: 'off', label: '关闭', hint: '不思考，最快，适合简单问题' },
  { id: 'low', label: '低', hint: '少量思考，适合常规或在意速度的问题' },
  { id: 'high', label: '高', hint: '多数难题的平衡选择' },
  { id: 'max', label: '最高', hint: '最难、质量优先的问题，耗时和费用最高' },
]

const STORAGE_KEY = 'mo.thinking.default'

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

/** Compact composer chip: the conversation's thinking level. Sticky per conversation; a switch
 *  after the first answer is explicit and re-reads the history once (one cache miss). */
export function ThinkingLevelPicker({ conversationId, hasHistory, disabled = false }: {
  conversationId: string
  hasHistory: boolean
  disabled?: boolean
}) {
  const settings = useNotebookSettings(conversationId)
  const write = useSettingsWrite(conversationId)
  const patch = usePatchNotebookSettings(conversationId)
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const appliedDefault = useRef(false)
  const server = settings.data
  const current: ThinkingChoice = (write.phase === 'saving' ? write.pending?.thinking : undefined) ?? server?.thinking ?? 'auto'
  const locked = disabled || !server || write.phase === 'saving' || write.phase === 'unknown'

  // A new conversation inherits the last level the user picked (persisted on this device).
  useEffect(() => {
    if (appliedDefault.current || !server || hasHistory || locked) return
    appliedDefault.current = true
    const remembered = rememberedThinking()
    if (remembered && remembered !== (server.thinking ?? 'auto')) {
      patch.mutate({ thinking: remembered, expected_revision: server.revision })
    }
  }, [server, hasHistory, locked, patch])

  useEffect(() => {
    if (!open) return
    const onDown = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  function choose(id: ThinkingChoice) {
    setOpen(false)
    try { globalThis.localStorage?.setItem(STORAGE_KEY, id) } catch { /* private mode */ }
    if (!server || id === current) return
    patch.mutate({ thinking: id, expected_revision: server.revision })
  }

  return (
    <div className="mo-think-pick" ref={rootRef}>
      <button
        type="button"
        className={`mo-think-trigger ${current !== 'auto' && current !== 'off' ? 'is-on' : ''}`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`思考程度：${thinkingLabel(current)}`}
        disabled={locked}
        onClick={() => setOpen((value) => !value)}
      >
        <Lightbulb aria-hidden="true" />
        <span>思考 · {thinkingLabel(current)}</span>
      </button>
      {open ? (
        <div role="menu" aria-label="选择思考程度" className="mo-think-menu">
          <p className="mo-think-menu-head">思考程度</p>
          {THINKING_OPTIONS.map((option) => (
            <button
              key={option.id}
              type="button"
              role="menuitemradio"
              aria-checked={option.id === current}
              className="mo-think-item"
              onClick={() => choose(option.id)}
            >
              <span className="mo-think-item-text">
                <b>{option.label}</b>
                <small>{option.hint}</small>
              </span>
              {option.id === current ? <Check aria-hidden="true" /> : null}
            </button>
          ))}
          <p className="mo-think-menu-foot">
            {hasHistory
              ? '本会话固定使用所选程度。中途切换会让下一轮重新读取整段历史（一次缓存未命中，费用略高）。'
              : '本会话会一直使用所选程度，新会话默认沿用上次的选择。'}
          </p>
        </div>
      ) : null}
    </div>
  )
}
