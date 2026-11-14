import { useLayoutEffect, useRef, useState, type RefObject } from 'react'

import { useNotebookSettings, usePatchNotebookSettings, useReloadNotebookSettings, useSettingsWrite } from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import type { NotebookSettings, NotebookSettingsResponse } from '@/types/notebook'

import { LensSelector } from './LensSelector'
import { dirtySettingsPatch, reconcileSettingsRead } from './settingsWrite'

export function NotebookSettingsDialog({
  notebookId,
  open,
  archived = false,
  showLens = true,
  onOpenChange,
  returnFocusRef,
}: {
  notebookId: string
  open: boolean
  archived?: boolean
  showLens?: boolean
  onOpenChange: (open: boolean) => void
  returnFocusRef?: RefObject<HTMLElement | null>
}) {
  const settings = useNotebookSettings(notebookId)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="mo-nb-dialog m3-notebook-settings max-w-lg" returnFocusRef={returnFocusRef}>
        <DialogHeader>
          <DialogTitle>学习目标与对话设置</DialogTitle>
          <DialogDescription>{showLens
            ? '保存在这个笔记本里。关注视角从下一轮对话、新的 Studio 产出或重新规划的路线开始生效。'
            : '学习目标和回复偏好保存在当前开题里。'}</DialogDescription>
        </DialogHeader>
        {settings.isPending ? <ActionFeedback state="loading" title="正在读取笔记本设置" /> : null}
        {settings.isError ? (
          <ActionFeedback
            state={settings.data ? 'stale' : 'read-error'}
            description={settings.data ? '仍显示上次读取的设置。' : '笔记本设置读取失败，请重试。'}
            action={<Button variant="outline" size="sm" onClick={() => void settings.refetch()}>重试</Button>}
          />
        ) : null}
        {settings.data ? (
          <SettingsForm notebookId={notebookId} server={settings.data} archived={archived} showLens={showLens} onOpenChange={onOpenChange} />
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function SettingsForm({
  notebookId,
  server,
  archived,
  showLens,
  onOpenChange,
}: {
  notebookId: string
  server: NotebookSettingsResponse
  archived: boolean
  showLens: boolean
  onOpenChange: (open: boolean) => void
}) {
  const patch = usePatchNotebookSettings(notebookId)
  const write = useSettingsWrite(notebookId)
  const reload = useReloadNotebookSettings(notebookId)
  const [draft, setDraft] = useState<NotebookSettings | null>(null)
  const latestDraft = useRef<NotebookSettings | null>(null)
  const [submittedDraft, setSubmittedDraft] = useState<NotebookSettings | null>(null)
  const [origin, setOrigin] = useState(server)
  const [reloadStatus, setReloadStatus] = useState<'idle' | 'pending' | 'error'>('idle')
  const shown = draft ?? server
  const dirty = draft != null && Object.keys(dirtySettingsPatch(origin, draft)).length > 0
  const external = dirty && server.revision !== origin.revision
  const saving = write.phase === 'saving' || patch.isPending
  const unknown = write.phase === 'unknown'
  const loadingLatest = reloadStatus === 'pending'

  useLayoutEffect(() => { latestDraft.current = draft }, [draft])

  // The shared settings writer can confirm a timed-out PATCH with its own server read.
  if (submittedDraft && patch.isError && patch.variables && write.phase === 'saved') {
    const { expected_revision, ...fields } = patch.variables
    if (reconcileSettingsRead(server, fields, expected_revision) === 'confirmed') {
      const newerEdits = dirtySettingsPatch(submittedDraft, draft ?? submittedDraft)
      setOrigin(server)
      setDraft(Object.keys(newerEdits).length > 0 ? { ...server, ...newerEdits } : null)
      setSubmittedDraft(null)
    }
  }

  function updateDraft(next: NotebookSettings | null) {
    latestDraft.current = next
    setDraft(next)
  }

  function edit<K extends keyof NotebookSettings>(key: K, value: NotebookSettings[K]) {
    const base = draft == null ? server : origin
    if (draft == null) setOrigin(server)
    const next = { ...(draft ?? server), [key]: value }
    const fields = dirtySettingsPatch(base, next)
    updateDraft(!saving && !unknown && Object.keys(fields).length === 0 ? null : next)
  }

  function applySaved(saved: NotebookSettingsResponse, submitted: NotebookSettings, closeWhenClean: boolean) {
    const newerEdits = dirtySettingsPatch(submitted, latestDraft.current ?? submitted)
    const hasNewerEdits = Object.keys(newerEdits).length > 0
    setOrigin(saved)
    updateDraft(hasNewerEdits ? { ...saved, ...newerEdits } : null)
    setSubmittedDraft(null)
    if (!hasNewerEdits && closeWhenClean) onOpenChange(false)
  }

  function save() {
    if (!draft || archived || saving || unknown || loadingLatest || write.phase === 'conflict') return
    const fields = dirtySettingsPatch(origin, draft)
    if (Object.keys(fields).length === 0) return
    setReloadStatus('idle')
    setSubmittedDraft(draft)
    patch.mutate({ ...fields, expected_revision: origin.revision }, { onSuccess: (saved) => applySaved(saved, draft, true) })
  }

  async function loadLatest() {
    const before = latestDraft.current
    const submitted = submittedDraft
    setReloadStatus('pending')
    try {
      const latest = await reload()
      if (unknown && write.pending && write.baseRevision != null) {
        if (submitted && reconcileSettingsRead(latest, write.pending, write.baseRevision) === 'confirmed') {
          applySaved(latest, submitted, false)
        }
      } else if (before === latestDraft.current) {
        setOrigin(latest)
        updateDraft(null)
        setSubmittedDraft(null)
      }
      setReloadStatus('idle')
    } catch {
      setReloadStatus('error')
    }
  }

  return (
    <>
      <div className="m3-notebook-settings-fields">
        <label className="grid gap-1.5" htmlFor={`${notebookId}-goal`}>
          <span className="font-medium">我想搞懂什么</span>
          <Textarea
            id={`${notebookId}-goal`}
            rows={2}
            value={shown.goal}
            disabled={archived}
            placeholder="例如：搞懂 HNSW 的插入和搜索流程，以及 M、ef 参数的影响"
            onChange={(event) => edit('goal', event.target.value)}
          />
        </label>
        <label className="grid gap-1.5">
          <span className="font-medium">重点模块 / 主题</span>
          <input className="mo-quiz-input" aria-label="重点模块" value={shown.focus} disabled={archived} placeholder="例如：hnswalg.h、searchBaseLayer" onChange={(event) => edit('focus', event.target.value)} />
        </label>
        {showLens ? <details className="m3-notebook-settings-group">
          <summary>关注视角</summary>
          <LensSelector name={`${notebookId}-lens`} value={shown.lens ?? server.lens} onChange={(lens) => edit('lens', lens)} disabled={archived} />
        </details> : null}
        <details className="m3-notebook-settings-group">
        <summary>学习水平与回复偏好</summary>
        <fieldset className="grid gap-1.5" disabled={archived}>
          <legend className="mb-1.5 font-medium">我的水平</legend>
          <div className="mo-seg">
            {([['beginner', '入门'], ['intermediate', '有基础'], ['expert', '专家']] as const).map(([value, label]) => (
              <button key={value} type="button" aria-pressed={shown.level === value} onClick={() => edit('level', value)}>{label}</button>
            ))}
          </div>
        </fieldset>
        <fieldset className="grid gap-1.5" disabled={archived}>
          <legend className="mb-1.5 font-medium">对话风格</legend>
          <div className="mo-seg">
            <button type="button" aria-pressed={shown.chat_mode === 'default'} onClick={() => edit('chat_mode', 'default')}>默认</button>
            <button type="button" aria-pressed={shown.chat_mode === 'tutor'} onClick={() => edit('chat_mode', 'tutor')}>导师模式</button>
          </div>
        </fieldset>
        <fieldset className="grid gap-1.5" disabled={archived}>
          <legend className="mb-1.5 font-medium">回复长度</legend>
          <div className="mo-seg">
            {([['shorter', '简短'], ['default', '默认'], ['longer', '详细']] as const).map(([value, label]) => (
              <button key={value} type="button" aria-pressed={shown.response_length === value} onClick={() => edit('response_length', value)}>{label}</button>
            ))}
          </div>
        </fieldset>
        </details>
      </div>
      {external || write.phase === 'conflict' ? (
        <ActionFeedback state="conflict" description="服务端已有新版设置。载入最新设置会替换未保存的草稿。" />
      ) : null}
      {unknown ? <ActionFeedback state="unknown" description={write.message} /> : null}
      {write.phase === 'error' ? <ActionFeedback state="submit-error" description={write.message} /> : null}
      {saving ? <ActionFeedback state="pending" title="保存设置中" /> : null}
      {loadingLatest ? <ActionFeedback state="loading" title="正在读取最新设置" /> : null}
      {reloadStatus === 'error' ? <ActionFeedback state="read-error" description="无法载入最新设置，草稿已保留。" /> : null}
      {dirty && !saving && !unknown ? <p className="text-sm" role="status">有未保存的修改</p> : null}
      <DialogFooter>
        {write.phase === 'conflict' || external || unknown ? (
          <Button type="button" variant="outline" disabled={saving || loadingLatest} onClick={() => void loadLatest()}>
            {unknown ? '重新确认' : '载入最新设置'}
          </Button>
        ) : null}
        <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
        <Button type="button" disabled={archived || !dirty || saving || unknown || loadingLatest || write.phase === 'conflict'} onClick={save}>保存</Button>
      </DialogFooter>
    </>
  )
}
