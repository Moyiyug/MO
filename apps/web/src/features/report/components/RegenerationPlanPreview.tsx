import { regenerationNextStep } from '../readerContract'

export interface RegenerationPreviewPlan {
  id: string
  fingerprint: string
  rewrite_sections: string[]
  revalidate_sections: string[]
  reuse_sections: string[]
  status: 'proposed' | 'approved' | 'claimed' | 'completed' | 'superseded'
}

interface RegenerationPlanPreviewProps {
  plan: RegenerationPreviewPlan
  onApprove: () => void
  onExecute: (planId: string, fingerprint: string) => void
  scopeError?: 'RESEARCH_REPLAN_REQUIRED' | 'FULL_REGENERATION_REQUIRED' | null
}

export function ReportRegenerationPreview({
  plan,
  onApprove,
  onExecute,
  scopeError = null,
}: RegenerationPlanPreviewProps) {
  return (
    <section aria-label="再生成预览" className="m3-sheet-card m3-sheet-card--tinted">
      <h2 className="m3-side-title !mb-2">再生成范围</h2>
      <p className="mt-2 text-sm">重写：{plan.rewrite_sections.join('、') || '无'}</p>
      <p className="mt-1 text-sm">仅重检：{plan.revalidate_sections.join('、') || '无'}</p>
      <p className="mt-1 text-sm">复用：{plan.reuse_sections.join('、') || '无'}</p>
      {scopeError && <p className="mt-2 text-sm text-m3-on-warn">{regenerationNextStep(scopeError)}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" className="ui-btn ui-btn--secondary ui-btn--sm" onClick={onApprove}>
          批准再生成计划
        </button>
        <button
          type="button"
          className="ui-btn ui-btn--primary ui-btn--sm"
          disabled={plan.status !== 'approved'}
          onClick={() => onExecute(plan.id, plan.fingerprint)}
        >
          执行再生成
        </button>
      </div>
    </section>
  )
}
