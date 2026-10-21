import { Check, Download, ExternalLink } from 'lucide-react'
import { useState } from 'react'

import { downloadFile, exportNotesPath, exportReportPath, notebookErrorText } from '@/api/notebooks'
import { routePaths } from '@/app/routePaths'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Segmented } from '@/components/ui/segmented'
import { Textarea } from '@/components/ui/textarea'
import type { NotebookSource } from '@/types/notebook'

type ExportFormat = 'md' | 'docx'

/** AUDIT F2: pick one target (radio rows), pick a format per row (MD | DOCX), one primary 导出. */
export function ExportDialog({
  notebookId,
  open,
  onOpenChange,
  sources,
  titleById,
}: {
  notebookId: string
  open: boolean
  onOpenChange: (open: boolean) => void
  sources: NotebookSource[]
  titleById: Record<string, string>
}) {
  const [error, setError] = useState<string | null>(null)
  const [target, setTarget] = useState('notes')
  const [formats, setFormats] = useState<Record<string, ExportFormat>>({})
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const tasks = [...new Map(sources.filter((s) => s.task_id).map((s) => [s.task_id!, s])).values()]
  const rows = [
    { key: 'notes', title: '全部笔记与产出', sub: '按时间顺序合并', path: (fmt: ExportFormat) => exportNotesPath(notebookId, fmt), file: 'mo-notebook', taskId: null as string | null },
    ...tasks.map((source) => ({
      key: source.task_id!,
      title: titleById[source.task_id!] ?? source.title,
      sub: '研究报告',
      path: (fmt: ExportFormat) => exportReportPath(source.task_id!, fmt),
      file: 'mo-report',
      taskId: source.task_id!,
    })),
  ]
  const selected = rows.find((row) => row.key === target) ?? rows[0]
  const formatOf = (key: string): ExportFormat => formats[key] ?? 'md'
  const run = async () => {
    setError(null)
    setBusy(true)
    try {
      const fmt = formatOf(selected.key)
      await downloadFile(selected.path(fmt), `${selected.file}.${fmt}`)
      setDone(true)
      globalThis.setTimeout(() => setDone(false), 1200)
    } catch (err) {
      setError(notebookErrorText(err, '导出失败。'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="mo-nb-dialog max-w-lg">
        <DialogHeader>
          <DialogTitle>导出</DialogTitle>
          <DialogDescription>选择内容和格式；PDF 用报告页的浏览器打印。</DialogDescription>
        </DialogHeader>
        <div className="mo-export-list" role="radiogroup" aria-label="导出内容">
          {rows.map((row) => (
            <div key={row.key} className={`mo-export-row ${row.key === selected.key ? 'is-selected' : ''}`} onClick={() => setTarget(row.key)}>
              <label className="mo-export-pick">
                <input type="radio" name="mo-export-target" checked={row.key === selected.key} onChange={() => setTarget(row.key)} />
                <span className="mo-export-radio" aria-hidden="true" />
                <span className="min-w-0"><b className="line-clamp-2">{row.title}</b><small>{row.sub}</small></span>
              </label>
              <Segmented
                ariaLabel={`${row.title} 格式`}
                size="sm"
                value={formatOf(row.key)}
                onChange={(fmt) => {
                  setTarget(row.key)
                  setFormats((current) => ({ ...current, [row.key]: fmt }))
                }}
                options={[{ value: 'md', label: 'MD' }, { value: 'docx', label: 'DOCX' }]}
              />
            </div>
          ))}
          {tasks.length === 0 ? <p className="mo-export-empty">勾选研究任务或来自任务的仓库来源后，这里会出现它的报告。</p> : null}
        </div>
        {error ? <p role="alert" className="ui-callout ui-callout--danger m-0 text-sm">{error}</p> : null}
        <DialogFooter className="mo-export-foot">
          {selected.taskId ? (
            <a className="ui-btn ui-btn--ghost mr-auto" href={routePaths.tasks.section(selected.taskId, 'report')} target="_blank" rel="noopener noreferrer">
              <ExternalLink aria-hidden="true" />打印 / PDF
            </a>
          ) : null}
          <Button variant="secondary" onClick={() => onOpenChange(false)}>取消</Button>
          <Button onClick={() => void run()} disabled={busy}>
            {busy ? <span className="mo-ring" aria-hidden="true" /> : done ? <Check aria-hidden="true" /> : <Download aria-hidden="true" />}
            {done ? '已导出' : '导出'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function CreateTaskDialog({
  open,
  onOpenChange,
  sources,
  onSubmit,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  sources: NotebookSource[]
  onSubmit: (goal: string) => void
}) {
  const repos = sources.filter((s) => s.kind === 'repo').map((s) => s.url).filter(Boolean)
  const initial = repos.length ? `深入调研 ${repos.join('、')} 的核心机制与实现取舍，并对照相关论文。` : ''
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open ? <CreateTaskForm initial={initial} onOpenChange={onOpenChange} onSubmit={onSubmit} /> : null}
    </Dialog>
  )
}

function CreateTaskForm({ initial, onOpenChange, onSubmit }: { initial: string; onOpenChange: (open: boolean) => void; onSubmit: (goal: string) => void }) {
  const [goal, setGoal] = useState(initial)
  return (
    <>
      <DialogContent className="mo-nb-dialog max-w-lg">
        <DialogHeader>
          <DialogTitle>新建研究任务</DialogTitle>
          <DialogDescription>一句话描述研究目标。发送后 Agent 会直接给出创建任务的审批卡，批准即创建。</DialogDescription>
        </DialogHeader>
        <Textarea autoFocus rows={4} value={goal} onChange={(event) => setGoal(event.target.value)} placeholder="例如：对比 hnswlib 与 faiss IVF 的召回/延迟取舍" />
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button disabled={goal.trim().length < 6} onClick={() => onSubmit(goal.trim())}>发起</Button>
        </DialogFooter>
      </DialogContent>
    </>
  )
}
