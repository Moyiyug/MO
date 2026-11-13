import type { ExperimentReview } from '@/types/experimentDesign'

const statusLabels = {
  blocked: '条件冲突',
  needs_information: '还需确认',
  conditionally_consistent: '已核对已知条件',
} as const

const severityRank = { block: 0, question: 1, note: 2 } as const

const fieldLabels: Record<string, string> = {
  experiment_design: '实验条件',
  objective: '实验目标',
  total_samples: '数据总量',
  held_out_samples: '留出量',
  disjoint_query_base: '查询与底库是否互斥',
  planned_base_sizes: '底库规模',
  evaluation_goal: '评测目标',
  candidate_scope: '候选库范围',
  truth_scope: '真值范围',
  returned_k: '返回数量',
  truth_k: '真值数量',
  varied_factors: '变化因素',
  claimed_single_factor: '单变量条件',
}

function fieldList(fields: string[]) {
  return fields.map(field => fieldLabels[field] ?? field).join('、')
}

export function ExperimentReviewPanel({ review, onReview, busy = false, bindingDetails = false, emphasizeAction = false }: {
  review?: ExperimentReview | null
  onReview?: () => void
  busy?: boolean
  bindingDetails?: boolean
  emphasizeAction?: boolean
}) {
  const issues = [...(review?.issues ?? [])].sort((a, b) => severityRank[a.severity] - severityRank[b.severity])
  return (
    <section aria-label="实验设计检查" className="grid gap-2 rounded-xl bg-m3-surface-container-low p-3 text-sm text-m3-on-surface">
      <h3 className="font-medium">实验设计检查</h3>
      {bindingDetails ? <p>检查范围为已声明的实验条件及其引用来源。</p> : null}
      <p role="status" className={review?.status === 'blocked' ? 'font-medium text-m3-error' : 'text-m3-on-surface-variant'}>
        {review ? statusLabels[review.status] : '未核对实验设计'}
      </p>
      {issues.length > 0 && (
        <ul className="list-disc space-y-1 pl-5">
          {issues.slice(0, 3).map(issue => <li key={`${issue.code}:${issue.field}`}>{issue.message}</li>)}
        </ul>
      )}
      {issues.length > 3 && (
        <details>
          <summary className="cursor-pointer text-m3-primary">查看其他 {issues.length - 3} 项</summary>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {issues.slice(3).map(issue => <li key={`${issue.code}:${issue.field}`}>{issue.message}</li>)}
          </ul>
        </details>
      )}
      {review && (bindingDetails || review.checked_fields.length > 0 || review.unconfirmed_fields.length > 0) && (
        <details className="text-m3-on-surface-variant">
          <summary className="cursor-pointer text-m3-primary">核对范围</summary>
          {review.checked_fields.length > 0 && <p className="mt-2">已核对 {fieldList(review.checked_fields)}</p>}
          {review.unconfirmed_fields.length > 0 && <p className="mt-2">待确认 {fieldList(review.unconfirmed_fields)}</p>}
          {bindingDetails ? <dl className="mt-2 grid gap-2 [overflow-wrap:anywhere]">
            <div><dt>实验条件指纹</dt><dd><code>{review.design_hash}</code></dd></div>
            <div><dt>引用来源绑定</dt><dd><code>{review.source_binding}</code></dd></div>
          </dl> : null}
        </details>
      )}
      {(review ? review.status !== 'conditionally_consistent' : bindingDetails) && onReview && (
        <button type="button" className={`m3-btn ${emphasizeAction ? 'm3-btn--filled' : 'm3-btn--outlined'} justify-self-start`} disabled={busy} onClick={onReview}>
          核对实验条件
        </button>
      )}
    </section>
  )
}
