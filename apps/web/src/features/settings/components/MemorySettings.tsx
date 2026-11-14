import { Brain, Check, Pencil, Plus, Search, Sparkles, Trash2, Undo2, X } from 'lucide-react'
import { useId, useState } from 'react'

import {
  type MemoryItem,
  type MemoryKind,
  type MemoryScope,
  useCreateMemory,
  useDeleteMemory,
  useEditMemory,
  useMemories,
  useRestoreMemory,
  useSaveMemorySettings,
} from '@/api/memory'
import { MOError } from '@/api/client'

const SCOPE_TABS: Array<{ value: MemoryScope | 'all'; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'user', label: '关于我' },
  { value: 'notebook', label: '笔记本' },
  { value: 'project', label: '复现项目' },
]
const KIND_LABEL: Record<MemoryKind, string> = { preference: '偏好', fact: '事实', episode: '经历', procedure: '做法' }

function sourceLabel(ref: string | null): string {
  if (!ref) return '手动添加'
  if (ref.startsWith('repro_run:')) return '来自复现问答'
  if (ref.startsWith('conversation:')) return '对话中自动记住'
  if (ref.startsWith('user:')) return '手动添加'
  return ref
}

function when(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function errText(e: unknown): string {
  if (e instanceof MOError) return e.message
  return '操作失败，请重试。'
}

export function MemorySettings() {
  const [scope, setScope] = useState<MemoryScope | 'all'>('all')
  const [q, setQ] = useState('')
  const [visibleCount, setVisibleCount] = useState(24)
  const [draft, setDraft] = useState('')
  const [draftKind, setDraftKind] = useState<MemoryKind>('preference')
  const [notice, setNotice] = useState<{ text: string; undoId?: string } | null>(null)
  const query = useMemories(scope, q)
  const create = useCreateMemory()
  const remove = useDeleteMemory()
  const restore = useRestoreMemory()
  const saveSettings = useSaveMemorySettings()
  const searchId = useId()
  const addId = useId()
  const settings = query.data?.settings
  const items = query.data?.items ?? []

  const add = async () => {
    try {
      const r = await create.mutateAsync({ content: draft, kind: draftKind, scope: 'user' })
      setDraft('')
      setNotice({ text: r.op === 'noop' ? '已有相同的记忆，没有重复添加。' : r.op === 'update' ? '已更新一条相近的旧记忆。' : '已记住。' })
    } catch (e) {
      setNotice({ text: errText(e) })
    }
  }

  const del = async (id: string) => {
    try {
      await remove.mutateAsync(id)
      setNotice({ text: '已删除一条记忆。', undoId: id })
    } catch (error) { setNotice({ text: errText(error) }) }
  }

  return (
    <section id="settings-memory" className="m3-settings-section m3-mem" aria-labelledby="settings-memory-title">
      <h2 id="settings-memory-title" className="m3-settings-h2">记忆</h2>
      <p className="m3-settings-lead">管理后续对话会用到的偏好与项目事实。</p>

      <div className="m3-card m3-settings-card">
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><Brain /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">在对话中使用记忆</p>
            <p className="m3-settings-row-sub">新对话开始时带上相关记忆（对所有对话类型生效）。关闭后不再读取，已有记忆保留。</p>
          </div>
          <button type="button" role="switch" className="m3-switch" aria-label="在对话中使用记忆"
            aria-checked={settings?.retrieval ?? false} disabled={!settings || saveSettings.isPending}
            onClick={() => void saveSettings.mutate({ retrieval: !settings?.retrieval })} />
        </div>
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><Sparkles /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">自动记住</p>
            <p className="m3-settings-row-sub">从对话中自动提取你明确说过的偏好与事实，重复的会合并、过时的会被新的替换。</p>
          </div>
          <button type="button" role="switch" className="m3-switch" aria-label="自动记住"
            aria-checked={settings?.auto_extract ?? false} disabled={!settings || saveSettings.isPending}
            onClick={() => void saveSettings.mutate({ auto_extract: !settings?.auto_extract })} />
        </div>
      </div>

      <form className="m3-card m3-settings-card m3-mem-add" onSubmit={(e) => { e.preventDefault(); if (draft.trim()) void add() }}>
        <div className="m3-field m3-key-field">
          <label htmlFor={addId}>添加一条记忆</label>
          <input id={addId} value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={2000}
            placeholder="例如：回答先给结论；我的电脑没有独立显卡" autoComplete="off" />
        </div>
        <div className="m3-key-actions">
          <select aria-label="记忆类型" className="m3-mem-kind" value={draftKind} onChange={(e) => setDraftKind(e.target.value as MemoryKind)}>
            {Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <button type="submit" className="m3-btn m3-btn--filled" disabled={!draft.trim() || create.isPending}><Plus aria-hidden />记住</button>
        </div>
      </form>

      {notice ? (
        <div className="m3-notice m3-notice--info m3-mem-notice" role="status">
          <span>{notice.text}</span>
          {notice.undoId ? (
            <button type="button" className="m3-btn" disabled={restore.isPending} onClick={() => restore.mutate(notice.undoId!, { onSuccess: () => setNotice({ text: '已恢复记忆。' }), onError: (error) => setNotice({ text: errText(error), undoId: notice.undoId }) })}><Undo2 aria-hidden />撤销</button>
          ) : null}
        </div>
      ) : null}

      <div className="m3-mem-toolbar">
        <div className="m3-mem-tabs" role="tablist" aria-label="记忆范围">
          {SCOPE_TABS.map((t) => (
            <button key={t.value} type="button" role="tab" aria-selected={scope === t.value}
              className="m3-chip" onClick={() => { setScope(t.value); setVisibleCount(24) }}>{t.label}</button>
          ))}
        </div>
        <div className="m3-mem-search">
          <Search aria-hidden />
          <label htmlFor={searchId} className="sr-only">搜索记忆</label>
          <input id={searchId} type="search" value={q} onChange={(e) => { setQ(e.target.value); setVisibleCount(24) }} placeholder="搜索记忆" />
        </div>
      </div>

      {query.isLoading ? <p className="m3-settings-row-sub">加载中…</p> : null}
      {query.isError ? <p className="m3-settings-row-sub" role="alert">记忆加载失败。<button type="button" className="m3-btn m3-btn--text" onClick={() => void query.refetch()}>重试</button></p> : null}
      {!query.isLoading && !query.isError && !items.length ? (
        <div className="m3-card m3-settings-card m3-mem-empty"><p className="m3-settings-row-sub">{q ? '没有匹配的记忆。' : '还没有记忆。和 MO 聊聊你的偏好，或在上面手动添加。'}</p></div>
      ) : null}
      <ul className="m3-mem-list" aria-label="记忆列表">
        {items.slice(0, visibleCount).map((m) => <MemoryRow key={m.id} item={m} onDelete={() => void del(m.id)} onError={(t) => setNotice({ text: t })} />)}
      </ul>
      {items.length > visibleCount ? <button type="button" className="m3-btn m3-btn--outlined" onClick={() => setVisibleCount((count) => count + 24)}>显示更多记忆（剩余 {items.length - visibleCount} 条）</button> : null}
    </section>
  )
}

function MemoryRow({ item, onDelete, onError }: { item: MemoryItem; onDelete: () => void; onError: (t: string) => void }) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(item.content)
  const edit = useEditMemory()
  const save = async () => {
    try {
      await edit.mutateAsync({ id: item.id, content: text })
      setEditing(false)
    } catch (e) {
      onError(errText(e))
    }
  }
  return (
    <li className="m3-card m3-mem-item">
      <div className="min-w-0 flex-1">
        {editing ? (
          <input aria-label="编辑记忆" className="m3-mem-edit" value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} autoFocus
            onKeyDown={(e) => { if (e.nativeEvent.isComposing || e.keyCode === 229) return; if (e.key === 'Enter') void save(); if (e.key === 'Escape') setEditing(false) }} />
        ) : (
          <p className="m3-mem-content">{item.content}</p>
        )}
        <p className="m3-mem-meta">
          <span className="m3-badge">{KIND_LABEL[item.kind] ?? item.kind}</span>
          <span>{sourceLabel(item.source_ref)}</span>
          <span>{when(item.updated_at)}</span>
        </p>
      </div>
      <div className="m3-mem-actions">
        {editing ? (
          <>
            <button type="button" className="m3-btn m3-btn--icon" aria-label="保存" onClick={() => void save()} disabled={!text.trim()}><Check /></button>
            <button type="button" className="m3-btn m3-btn--icon" aria-label="取消" onClick={() => { setEditing(false); setText(item.content) }}><X /></button>
          </>
        ) : (
          <>
            <button type="button" className="m3-btn m3-btn--icon" aria-label="编辑" onClick={() => setEditing(true)}><Pencil /></button>
            <button type="button" className="m3-btn m3-btn--icon" aria-label="删除" onClick={onDelete}><Trash2 /></button>
          </>
        )}
      </div>
    </li>
  )
}
