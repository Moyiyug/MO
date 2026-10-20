import { Download, ExternalLink } from 'lucide-react'
import { useState } from 'react'

import { downloadFile, exportNotesPath, exportReportPath, notebookErrorText } from '@/api/notebooks'
import { routePaths } from '@/app/routePaths'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import type { NotebookSource } from '@/types/notebook'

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
  const tasks = [...new Map(sources.filter((s) => s.task_id).map((s) => [s.task_id!, s])).values()]
  const run = async (path: string, name: string) => {
    setError(null)
    try {
      await downloadFile(path, name)
    } catch (err) {
      setError(notebookErrorText(err, '导出失败。'))
    }
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="mo-nb-dialog max-w-lg">
        <DialogHeader>
          <DialogTitle>导出</DialogTitle>
          <DialogDescription>导出笔记本里的笔记与 Studio 产出，或关联研究任务的报告。PDF 请用浏览器打印另存。</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 text-sm">
          <div className="mo-export-row">
            <span><b>全部笔记与产出</b><small>按时间顺序合并</small></span>
            <div className="flex gap-2">
              <Button size="sm" variant="outline" onClick={() => void run(exportNotesPath(notebookId, 'md'), 'mo-notebook.md')}><Download aria-hidden="true" />MD</Button>
              <Button size="sm" variant="outline" onClick={() => void run(exportNotesPath(notebookId, 'docx'), 'mo-notebook.docx')}><Download aria-hidden="true" />DOCX</Button>
            </div>
          </div>
          {tasks.map((source) => {
            const name = titleById[source.task_id!] ?? source.title
            return (
              <div key={source.task_id} className="mo-export-row">
                <span><b className="line-clamp-2">{name}</b><small>研究报告</small></span>
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" onClick={() => void run(exportReportPath(source.task_id!, 'md'), 'mo-report.md')}><Download aria-hidden="true" />MD</Button>
                  <Button size="sm" variant="outline" onClick={() => void run(exportReportPath(source.task_id!, 'docx'), 'mo-report.docx')}><Download aria-hidden="true" />DOCX</Button>
                  <Button size="sm" variant="ghost" asChild>
                    <a href={routePaths.tasks.section(source.task_id!, 'report')} target="_blank" rel="noopener noreferrer">
                      <ExternalLink aria-hidden="true" />打印/PDF
                    </a>
                  </Button>
                </div>
              </div>
            )
          })}
          {tasks.length === 0 ? <p className="mo-nb-muted text-xs">勾选一个研究任务或来自任务的仓库来源后，可以在这里导出它的报告。</p> : null}
          {error ? <p role="alert" className="text-[var(--mo-danger)]">{error}</p> : null}
        </div>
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
