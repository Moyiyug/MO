import { useReportVersions } from '@/api/reportV3'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useRegenerationFlow } from '@/features/report/components/RegenerationFlow'
import type { ArtifactType, RegenerateArtifactRequest, RegenerationResult } from '@/types'
import { ARTIFACT_PRESENTATIONS } from '../artifactPresentation'

export function ArtifactRegenerateDialog({ taskId, open, artifactType, baseVersion, onOpenChange, onRegenerate, onComplete, onDiscard, onReloadBase }: {
  taskId: string
  open: boolean
  artifactType: ArtifactType
  baseVersion: number
  onOpenChange: (open: boolean) => void
  onRegenerate: (payload: RegenerateArtifactRequest) => Promise<RegenerationResult>
  onComplete: (result: RegenerationResult) => boolean
  onDiscard: () => void
  onReloadBase: () => Promise<number>
}) {
  const versions = useReportVersions(taskId, { enabled: open })
  const reportVersion = versions.data?.reduce((latest, item) => Math.max(latest, item.version), 0)
  const flow = useRegenerationFlow({ taskId, targetKind: 'artifact', targetKey: artifactType, baseVersion, reportVersion: versions.isError ? undefined : reportVersion, onExecute: onRegenerate, onComplete, onReloadBase: async () => { const result = await versions.refetch(); if (result.isError) throw result.error; const reportBase = result.data?.reduce((latest, item) => Math.max(latest, item.version), 0); if (!reportBase) throw new Error('No report version'); return { baseVersion: await onReloadBase(), reportVersion: reportBase } } })
  return <Dialog open={open} onOpenChange={onOpenChange}>
    <DialogContent className="m3-regeneration-dialog">
      <DialogHeader>
        <DialogTitle>定向再生成{ARTIFACT_PRESENTATIONS[artifactType].label}</DialogTitle>
        <DialogDescription>将基于产物版本 {flow.baseVersion} 创建新版本。现有版本、反馈与历史会保留，不会就地覆盖。先核对服务端计划，批准后仍需单独执行。</DialogDescription>
      </DialogHeader>
      {versions.isError && <ActionFeedback state="read-error" description="无法核对报告版本，反馈仍保留。" action={<Button variant="outline" onClick={() => void versions.refetch()}>重试读取版本</Button>} />}
      {!versions.isLoading && !versions.isError && !reportVersion && <ActionFeedback state="waiting" description="需先生成对应报告，才能预览产物重写的影响范围。" />}
      {flow.content}
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="ghost" disabled={!flow.canDiscard} onClick={() => { flow.discard(); onDiscard() }}>放弃本次反馈</Button>
        <Button variant="outline" onClick={() => onOpenChange(false)}>关闭并保留反馈</Button>
      </div>
    </DialogContent>
  </Dialog>
}
