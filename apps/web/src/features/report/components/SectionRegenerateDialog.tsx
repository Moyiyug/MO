import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { CanonicalReportSectionKey, RegenerateSectionRequest, RegenerationResult } from '@/types'
import { useRegenerationFlow } from './RegenerationFlow'

export function SectionRegenerateDialog({ taskId, open, sectionKey, sectionTitle, baseVersion, onOpenChange, onRegenerate, onComplete, onReloadBase, onDiscard }: {
  taskId: string
  open: boolean
  sectionKey: CanonicalReportSectionKey
  sectionTitle: string
  baseVersion: number
  onOpenChange: (open: boolean) => void
  onRegenerate: (payload: RegenerateSectionRequest) => Promise<RegenerationResult>
  onComplete: (result: RegenerationResult) => boolean
  onReloadBase: () => Promise<{ baseVersion: number; reportVersion: number }>
  onDiscard: () => void
}) {
  const flow = useRegenerationFlow({ taskId, targetKind: 'section', targetKey: sectionKey, baseVersion, reportVersion: baseVersion, onExecute: onRegenerate, onComplete, onReloadBase })
  return <Dialog open={open} onOpenChange={onOpenChange}>
    <DialogContent className="m3-regeneration-dialog">
      <DialogHeader>
        <DialogTitle>定向再生成{sectionTitle}</DialogTitle>
        <DialogDescription>基于报告版本 {flow.baseVersion} 创建新报告版本，旧版本与反馈保留。重写、重检、复用章节及产物范围由下方服务端计划确定。批准后仍需单独执行。</DialogDescription>
      </DialogHeader>
      {flow.content}
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="ghost" disabled={!flow.canDiscard} onClick={() => { flow.discard(); onDiscard() }}>放弃本次反馈</Button>
        <Button variant="outline" onClick={() => onOpenChange(false)}>关闭并保留反馈</Button>
      </div>
    </DialogContent>
  </Dialog>
}
