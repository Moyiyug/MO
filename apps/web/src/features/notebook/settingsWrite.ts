import type { NotebookSettings, NotebookSettingsResponse } from '@/types/notebook'

export type SettingsPatchFields = Partial<Pick<NotebookSettings, 'goal' | 'level' | 'focus' | 'chat_mode' | 'response_length' | 'guided' | 'lens' | 'thinking'>>

export interface NotebookSettingsPatchBody extends SettingsPatchFields {
  expected_revision: number
}

export type SettingsWritePhase = 'idle' | 'saving' | 'saved' | 'unknown' | 'conflict' | 'error'

export interface SettingsWriteState {
  phase: SettingsWritePhase
  pending: SettingsPatchFields | null
  message: string | null
  baseRevision: number | null
}

export const IDLE_SETTINGS_WRITE: SettingsWriteState = {
  phase: 'idle',
  pending: null,
  message: null,
  baseRevision: null,
}

export const SETTINGS_SAVING = '保存中'
export const SETTINGS_SAVED = '已保存'
export const LENS_SWITCHED = '已切换，下一轮生效'
export const SETTINGS_UNKNOWN = '保存结果待确认'
export const SETTINGS_UNKNOWN_UNREAD = '保存结果待确认。读取失败，请重新确认。'
export const SETTINGS_CONFLICT = '设置已在其他页面修改，请载入最新设置后重试。'
export const SETTINGS_REJECTED = '没有保存。已保存的设置未改变。'
export const RUN_BLOCKED_TEXT = '设置还在保存或结果待确认，先不开始新的一轮。'
export const GUIDED_LENS_NOTE = '当前路线沿用原视角，重新规划后采用新视角。'

const FIELDS = ['goal', 'level', 'focus', 'chat_mode', 'response_length', 'guided', 'lens'] as const

export function dirtySettingsPatch(base: NotebookSettings, draft: NotebookSettings): SettingsPatchFields {
  const patch: SettingsPatchFields = {}
  if (draft.goal !== base.goal) patch.goal = draft.goal
  if (draft.level !== base.level) patch.level = draft.level
  if (draft.focus !== base.focus) patch.focus = draft.focus
  if (draft.chat_mode !== base.chat_mode) patch.chat_mode = draft.chat_mode
  if (draft.response_length !== base.response_length) patch.response_length = draft.response_length
  if (Boolean(draft.guided) !== Boolean(base.guided)) patch.guided = Boolean(draft.guided)
  if (draft.lens && draft.lens !== base.lens) patch.lens = draft.lens
  return patch
}

export type SettingsReconcile = 'confirmed' | 'conflict' | 'pending'

/** A reread after a timeout. An unchanged revision is still unknown, not a failure. */
export function reconcileSettingsRead(
  latest: NotebookSettingsResponse,
  attempted: SettingsPatchFields,
  expectedRevision: number,
): SettingsReconcile {
  const matched = FIELDS.every((key) => !(key in attempted) || latest[key] === attempted[key])
  if (matched && Object.keys(attempted).length > 0) return 'confirmed'
  if (latest.revision !== expectedRevision) return 'conflict'
  return 'pending'
}

export function settingsWriteBlocksRuns(state: SettingsWriteState | undefined): boolean {
  return state?.phase === 'saving' || state?.phase === 'unknown'
}

export function settingsChannel(notebookId: string): string {
  return `mo-notebook-settings:${notebookId}`
}
