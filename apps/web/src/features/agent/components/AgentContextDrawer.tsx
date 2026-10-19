import { ExternalLink } from 'lucide-react'
import { Link } from 'react-router-dom'

import { useEvidence } from '@/api/evidence'
import { useTask } from '@/api/tasks'
import { routePaths } from '@/app/routePaths'
import { EvidenceCard } from '@/components/common/EvidenceCard'
import { SupportingDrawer } from '@/components/common/SupportingDrawer'
import { Button } from '@/components/ui/button'
import { useAgentUiStore } from '@/stores/agentUiStore'
import { EVIDENCE_STRENGTH_COPY, TASK_STATUS_COPY } from '@/lib/uiCopy'

import { safeBusinessText } from '../toolPresentation'

export interface AgentContextDrawerProps {
  evidenceTaskIds?: Record<string, string>
}

export function AgentContextDrawer({ evidenceTaskIds = {} }: AgentContextDrawerProps) {
  const target = useAgentUiStore((state) => state.contextDrawer)
  const closeContext = useAgentUiStore((state) => state.closeContext)
  const taskId = target?.kind === 'task'
    ? target.id
    : target?.kind === 'evidence'
      ? evidenceTaskIds[target.id]
      : undefined
  const task = useTask(taskId, { enabled: Boolean(taskId) })
  const evidence = useEvidence(taskId, target?.kind === 'evidence')
  const selectedEvidence = target?.kind === 'evidence'
    ? evidence.data?.find((item) => item.id === target.id)
    : undefined

  return (
    <SupportingDrawer
      open={Boolean(target)}
      onClose={closeContext}
      title="研究上下文"
      width="md"
    >
      {target?.kind === 'task' ? (
        task.isLoading ? <p role="status">正在加载任务上下文…</p> :
        task.isError || !task.data ? (
          <div role="alert" className="space-y-3">
            <p>任务上下文暂时无法加载；对话仍可继续查看。</p>
            <Button type="button" size="sm" variant="outline" onClick={() => void task.refetch()}>重试</Button>
          </div>
        ) : (
          <div className="min-w-0 space-y-4">
            <div>
              <p className="text-xs font-semibold tracking-[0.16em] text-[var(--mo-blue)] uppercase">Task</p>
              <h2 className="mt-2 break-words text-lg font-semibold">{safeBusinessText(task.data.goal, '研究任务')}</h2>
              <p className="mt-2 text-sm text-[var(--mo-ink-muted)]">服务端状态：{TASK_STATUS_COPY[task.data.status]?.label ?? '状态待确认'}</p>
            </div>
            <Link className="inline-flex items-center gap-1 text-sm font-medium text-[var(--mo-blue)]" to={routePaths.tasks.detail(task.data.task_id)}>
              打开完整任务 <ExternalLink aria-hidden="true" className="size-3.5" />
            </Link>
          </div>
        )
      ) : null}

      {target?.kind === 'evidence' ? (
        !taskId ? (
          <p role="alert">无法确定这条证据所属的任务，请从任务证据页查看。</p>
        ) : evidence.isLoading ? <p role="status">正在加载证据…</p> :
        evidence.isError ? (
          <div role="alert" className="space-y-3">
            <p>证据暂时无法加载；对话内容不受影响。</p>
            <Button type="button" size="sm" variant="outline" onClick={() => void evidence.refetch()}>重试</Button>
          </div>
        ) : selectedEvidence ? (
          <div className="min-w-0 space-y-4">
            <p className="text-xs font-semibold tracking-[0.16em] text-[var(--mo-blue)] uppercase">Evidence</p>
            <EvidenceCard
              active
              item={{
                reader_ref: 'E',
                evidence_id: selectedEvidence.id,
                source_title: safeBusinessText(selectedEvidence.source_uri, '证据来源'),
                source_type: selectedEvidence.source_type,
                source_uri: selectedEvidence.source_uri,
                locator: selectedEvidence.locator ?? null,
                strength: selectedEvidence.strength,
                relationship: 'support',
                excerpt: safeBusinessText(selectedEvidence.quote_or_summary, '证据摘要无法安全显示。'),
                captured_at: selectedEvidence.created_at,
                affected_section_keys: [],
                affected_claim_ids: [],
                artifact_references: [],
                artifact_provenance: [],
                also_used_in_report_versions: [],
              }}
            />
            <p className="text-xs text-[var(--mo-ink-muted)]">证据强度：{EVIDENCE_STRENGTH_COPY[selectedEvidence.strength]?.label ?? '待确认'}</p>
            <Link className="inline-flex items-center gap-1 text-sm font-medium text-[var(--mo-blue)]" to={`${routePaths.tasks.section(taskId, 'evidence')}#evidence-${encodeURIComponent(selectedEvidence.id)}`}>
              在任务中查看证据 <ExternalLink aria-hidden="true" className="size-3.5" />
            </Link>
          </div>
        ) : <p>未找到这条证据；它可能已被新版本替代。</p>
      ) : null}

      {target?.kind === 'artifact' ? (
        <div className="space-y-3">
          <p className="text-xs font-semibold tracking-[0.16em] text-[var(--mo-blue)] uppercase">Artifact</p>
          <p>研究产物详情将在产物工作台接入后展示。当前不会推测或渲染未知产物内容。</p>
          <Link className="inline-flex items-center gap-1 text-sm font-medium text-[var(--mo-blue)]" to={routePaths.tasks.list()}>
            打开任务工作台 <ExternalLink aria-hidden="true" className="size-3.5" />
          </Link>
        </div>
      ) : null}

      {target?.kind === 'tool' ? (
        <div className="space-y-3">
          <p className="text-xs font-semibold tracking-[0.16em] text-[var(--mo-blue)] uppercase">Tool record</p>
          <p>该能力调用由服务端审计记录。为保护敏感信息，这里不展示原始参数或返回 JSON。</p>
        </div>
      ) : null}
    </SupportingDrawer>
  )
}
