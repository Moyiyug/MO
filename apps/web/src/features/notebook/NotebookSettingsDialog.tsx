import { useState, type RefObject } from 'react'

import { useNotebookSettings, usePatchNotebookSettings, useReloadNotebookSettings, useSettingsWrite } from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import type { NotebookSettings, NotebookSettingsResponse } from '@/types/notebook'

import { LensSelector } from './LensSelector'
import { dirtySettingsPatch } from './settingsWrite'

export function NotebookSettingsDialog({
  notebookId,
  open,
  archived = false,
  onOpenChange,
  returnFocusRef,
}: {
  notebookId: string
  open: boolean
  archived?: boolean
  onOpenChange: (open: boolean) => void
  returnFocusRef?: RefObject<HTMLElement | null>
}) {
  const settings = useNotebookSettings(notebookId)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="mo-nb-dialog max-w-lg" returnFocusRef={returnFocusRef}>
        <DialogHeader>
          <DialogTitle>学习目标与对话设置</DialogTitle>
          <DialogDescription>保存在这个笔记本里。关注视角从下一轮对话、新的 Studio 产出或重新规划的路线开始生效。</DialogDescription>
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
          <SettingsForm notebookId={notebookId} server={settings.data} archived={archived} onOpenChange={onOpenChange} />
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function SettingsForm({
  notebookId,
  server,
  archived,
  onOpenChange,
}: {
  notebookId: string
  server: NotebookSettingsResponse
  archived: boolean
  onOpenChange: (open: boolean) => void
}) {
  const patch = usePatchNotebookSettings(notebookId)
  const write = useSettingsWrite(notebookId)
  const reload = useReloadNotebookSettings(notebookId)
  const [draft, setDraft] = useState<NotebookSettings | null>(null)
  const [origin, setOrigin] = useState(server)
  const shown = draft ?? server
  const dirty = draft != null && Object.keys(dirtySettingsPatch(origin, draft)).length > 0
  const external = dirty && server.revision !== origin.revision

  function edit<K extends keyof NotebookSettings>(key: K, value: NotebookSettings[K]) {
    const base = draft == null ? server : origin
    if (draft == null) setOrigin(server)
    const next = { ...(draft ?? server), [key]: value }
    const fields = dirtySettingsPatch(base, next)
    setDraft(Object.keys(fields).length === 0 ? null : next)
  }

  function save() {
    if (!draft || archived || write.phase === 'saving') return
    const fields = dirtySettingsPatch(origin, draft)
    if (Object.keys(fields).length === 0) return
    patch.mutate({ ...fields, expected_revision: origin.revision }, { onSuccess: () => onOpenChange(false) })
  }

  return (
    <>
      <div className="grid gap-4 text-sm">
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
        <fieldset className="grid gap-1.5" disabled={archived}>
          <legend className="mb-1.5 font-medium">关注视角</legend>
          <LensSelector name={`${notebookId}-lens`} value={shown.lens ?? server.lens} onChange={(lens) => edit('lens', lens)} disabled={archived} />
        </fieldset>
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
      </div>
      {external ? <p role="alert">设置已在其他页面修改。草稿还在，载入最新设置会丢掉这些未保存的修改。</p> : null}
      {write.message ? <p role={write.phase === 'conflict' || write.phase === 'error' ? 'alert' : 'status'}>{write.message}</p> : null}
      <DialogFooter>
        {write.phase === 'conflict' || external ? (
          <Button type="button" variant="outline" onClick={() => void reload().then((latest) => { setOrigin(latest); setDraft(null) })}>载入最新设置</Button>
        ) : null}
        <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
        <Button type="button" disabled={archived || !dirty || write.phase === 'saving'} onClick={save}>保存</Button>
      </DialogFooter>
    </>
  )
}
