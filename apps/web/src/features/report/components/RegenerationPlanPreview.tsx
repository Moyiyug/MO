import { regenerationNextStep } from '../readerContract'
import { Button } from '@/components/ui/button'
import { ARTIFACT_PRESENTATIONS } from '@/features/research-artifacts/artifactPresentation'
import type { ArtifactType, SuggestedBudget } from '@/types'

const SECTION_LABELS: Record<string, string> = {
  conclusion: '结论', problem_framing: '问题界定', research_landscape: '研究全景',
  method_comparison: '方法对比', gaps_and_contradictions: '缺口与矛盾', experiment_plan: '实验计划',
  decision_path: '决策路径', limitations_and_references: '局限与参考',
}
const sectionNames = (keys: string[]) => keys.map((key) => SECTION_LABELS[key] ?? key).join('、') || '无'

export interface RegenerationPreviewPlan {
  id: string
  fingerprint: string
  rewrite_sections: string[]
  revalidate_sections: string[]
  reuse_sections: string[]
  status: 'proposed' | 'approved' | 'claimed' | 'completed' | 'superseded'
  base_snapshot_version?: number
  artifact_types_to_rebuild?: ArtifactType[]
  proposed_budget?: SuggestedBudget
}

interface RegenerationPlanPreviewProps {
  plan: RegenerationPreviewPlan
  onApprove: () => void
  onExecute: (planId: string, fingerprint: string) => void
  scopeError?: 'RESEARCH_REPLAN_REQUIRED' | 'FULL_REGENERATION_REQUIRED' | null
  pending?: boolean
}

export function ReportRegenerationPreview({
  plan,
  onApprove,
  onExecute,
  scopeError = null,
  pending = false,
}: RegenerationPlanPreviewProps) {
  return (
    <section aria-label="再生成预览" className="m3-sheet-card m3-sheet-card--tinted">
      <h2 className="m3-side-title !mb-2">再生成范围</h2>
      {plan.base_snapshot_version && <p>基于报告版本 {plan.base_snapshot_version}；执行后创建新版本。</p>}
      {plan.artifact_types_to_rebuild && <p>重建产物：{plan.artifact_types_to_rebuild.map((type) => ARTIFACT_PRESENTATIONS[type].label).join('、') || '无'}</p>}
      <p className="mt-2 text-sm">重写：{sectionNames(plan.rewrite_sections)}</p>
      <p className="mt-1 text-sm">仅重检：{sectionNames(plan.revalidate_sections)}</p>
      <p className="mt-1 text-sm">复用：{sectionNames(plan.reuse_sections)}</p>
      {plan.proposed_budget && <p className="mt-3 text-sm">执行额度：最多 {plan.proposed_budget.max_logical_calls} 次模型调用、{plan.proposed_budget.max_transport_attempts} 次传输尝试、{plan.proposed_budget.max_wall_seconds} 秒。批准仅授予额度，执行才开始生成并可能产生费用。</p>}
      {scopeError && <p className="mt-2 text-sm text-m3-on-warn">{regenerationNextStep(scopeError)}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button type="button" variant={plan.status === 'proposed' ? 'default' : 'outline'} disabled={pending || plan.status !== 'proposed'} onClick={onApprove}>
          批准再生成计划
        </Button>
        <Button
          type="button"
          variant={plan.status === 'approved' ? 'default' : 'outline'}
          disabled={pending || plan.status !== 'approved'}
          onClick={() => onExecute(plan.id, plan.fingerprint)}
        >
          执行再生成
        </Button>
      </div>
    </section>
  )
}
