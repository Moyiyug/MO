import { useState } from 'react'

import { useNotebookSettings, useUpdateNotebookSettings } from '@/api/notebooks'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import type { NotebookSettings } from '@/types/notebook'

const DEFAULTS: NotebookSettings = { goal: '', level: 'intermediate', focus: '', chat_mode: 'default', response_length: 'default' }

export function NotebookSettingsDialog({ notebookId, open, onOpenChange }: { notebookId: string; open: boolean; onOpenChange: (open: boolean) => void }) {
  const settings = useNotebookSettings(notebookId)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open ? <SettingsForm key={settings.dataUpdatedAt} notebookId={notebookId} initial={settings.data ?? DEFAULTS} onOpenChange={onOpenChange} /> : null}
    </Dialog>
  )
}

function SettingsForm({ notebookId, initial, onOpenChange }: { notebookId: string; initial: NotebookSettings; onOpenChange: (open: boolean) => void }) {
  const update = useUpdateNotebookSettings()
  const [draft, setDraft] = useState<NotebookSettings>(initial)
  const set = <K extends keyof NotebookSettings>(key: K, value: NotebookSettings[K]) => setDraft((d) => ({ ...d, [key]: value }))
  return (
    <>
      <DialogContent className="mo-nb-dialog max-w-lg">
        <DialogHeader>
          <DialogTitle>学习目标与对话设置</DialogTitle>
          <DialogDescription>保存在这个笔记本里，对话和 Studio 的所有产出都会按它定制。</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 text-sm">
          <label className="grid gap-1.5">
            <span className="font-medium">我想搞懂什么</span>
            <Textarea rows={2} value={draft.goal} placeholder="例如：搞懂 HNSW 的插入和搜索流程，以及 M、ef 参数的影响" onChange={(e) => set('goal', e.target.value)} />
          </label>
          <label className="grid gap-1.5">
            <span className="font-medium">重点模块 / 主题</span>
            <input className="mo-quiz-input" value={draft.focus} placeholder="例如：hnswalg.h、searchBaseLayer" onChange={(e) => set('focus', e.target.value)} />
          </label>
          <fieldset className="grid gap-1.5">
            <legend className="mb-1.5 font-medium">我的水平</legend>
            <div className="mo-seg">
              {([['beginner', '入门'], ['intermediate', '有基础'], ['expert', '专家']] as const).map(([value, label]) => (
                <button key={value} type="button" aria-pressed={draft.level === value} onClick={() => set('level', value)}>{label}</button>
              ))}
            </div>
          </fieldset>
          <fieldset className="grid gap-1.5">
            <legend className="mb-1.5 font-medium">对话风格</legend>
            <div className="mo-seg">
              <button type="button" aria-pressed={draft.chat_mode === 'default'} onClick={() => set('chat_mode', 'default')}>默认</button>
              <button type="button" aria-pressed={draft.chat_mode === 'tutor'} onClick={() => set('chat_mode', 'tutor')}>导师模式</button>
            </div>
            <span className="mo-nb-muted text-xs">导师模式会一步步讲解，回答后追问一个检验理解的问题或建议下一个要读的文件。</span>
          </fieldset>
          <fieldset className="grid gap-1.5">
            <legend className="mb-1.5 font-medium">回复长度</legend>
            <div className="mo-seg">
              {([['shorter', '简短'], ['default', '默认'], ['longer', '详细']] as const).map(([value, label]) => (
                <button key={value} type="button" aria-pressed={draft.response_length === value} onClick={() => set('response_length', value)}>{label}</button>
              ))}
            </div>
          </fieldset>
        </div>
        {update.isError ? <p role="alert" className="text-sm text-[var(--mo-danger)]">保存失败，请重试。</p> : null}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button
            type="button"
            disabled={update.isPending}
            onClick={() => update.mutate({ notebookId, settings: draft }, { onSuccess: () => onOpenChange(false) })}
          >
            保存
          </Button>
        </DialogFooter>
      </DialogContent>
    </>
  )
}
