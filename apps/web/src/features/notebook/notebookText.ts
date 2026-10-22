import { safeBusinessText } from '@/features/agent/toolPresentation'
import { TASK_STATUS_COPY } from '@/lib/uiCopy'
import type { NotebookSource } from '@/types/notebook'

const TASK_ID = /\b[0-9a-f]{32}\b/g

/** Replace raw task ids (32-hex) in legacy text with the task title, or a neutral word. */
export function maskTaskIds(text: string, titleById: Record<string, string> = {}): string {
  return text.replace(TASK_ID, (id) => {
    const title = titleById[id]
    return title ? `「${title}」` : '该任务'
  })
}

export function taskStatusLabel(status: string | null | undefined): string {
  if (!status) return '未知状态'
  return TASK_STATUS_COPY[status]?.label ?? status
}

export function relativeTime(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return '—'
  const value = new Date(iso)
  if (Number.isNaN(value.getTime())) return '—'
  const seconds = Math.round((now.getTime() - value.getTime()) / 1000)
  if (seconds < 60) return '刚刚'
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${minutes} 分钟前`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} 小时前`
  const days = Math.round(hours / 24)
  if (days < 7) return `${days} 天前`
  return value.toLocaleDateString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' })
}

export const SOURCE_KIND_LABEL: Record<string, string> = {
  repo: '代码仓库',
  task: '研究任务',
  url: '网页',
  text: '粘贴文本',
  file: '文件',
  note: '笔记',
  paper: '论文',
}

export function notebookTitle(title: string | null | undefined, titleById: Record<string, string> = {}): string {
  const clean = maskTaskIds(title?.trim() ?? '', titleById)
  return clean ? safeBusinessText(clean, '笔记本名称无法安全显示') : '未命名笔记本'
}

/** Keep `backticks` only on the first mention of an identifier across a lesson's separate fragments. */
export function codeOnFirstMention(texts: string[]): string[] {
  const seen = new Set<string>()
  return texts.map((text) =>
    text.replace(/`([^`\n]+)`/g, (whole, inner: string) => {
      const key = inner.trim()
      // plain text again, so escape what Markdown would otherwise read as emphasis / links
      if (seen.has(key)) return inner.replace(/[\\*_[\]<>~|]/g, (ch) => `\\${ch}`)
      seen.add(key)
      return whole
    }),
  )
}

/** "Malkov 等 · 2016 · 12 页" or "… · 仅摘要" when the full text could not be read. */
export function paperLine(source: NotebookSource): string {
  const info = source.paper ?? {}
  const first = info.authors?.[0]?.split(/\s+/).slice(-1)[0]
  const who = first ? `${first}${(info.authors?.length ?? 0) > 1 ? ' 等' : ''}` : '论文'
  const parts = [who]
  if (info.year) parts.push(String(info.year))
  parts.push(info.abstract_only ? '仅摘要' : info.pages ? `${info.pages} 页` : '全文')
  return parts.join(' · ')
}

