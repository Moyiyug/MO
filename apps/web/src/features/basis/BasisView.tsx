import { useSearchParams } from 'react-router-dom'

import { ComparisonView } from '@/features/comparison/ComparisonView'
import { EvidenceView } from '@/features/evidence/EvidenceView'
import { ResearchArtifactsView } from '@/features/research-artifacts/ResearchArtifactsView'

export type BasisTab = 'evidence' | 'comparison' | 'artifacts'

const BASIS_TABS: Array<{ id: BasisTab; label: string }> = [
  { id: 'evidence', label: '证据' },
  { id: 'comparison', label: '对比' },
  { id: 'artifacts', label: '科研产物' },
]

function parseBasisTab(value: string | null): BasisTab {
  if (value === 'evidence' || value === 'comparison' || value === 'artifacts') return value
  return 'evidence'
}

export function BasisView({ taskId }: { taskId: string }) {
  const [params, setParams] = useSearchParams()
  const tab = parseBasisTab(params.get('tab'))

  return (
    <div className="m3-basis min-w-0">
      <h1 className="sr-only">依据</h1>
      <div className="m3-tabs m3-tabs--secondary m3-basis-tabs" role="tablist" aria-label="依据分类">
        {BASIS_TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            className="m3-tab"
            aria-selected={item.id === tab}
            onClick={() => {
              setParams((prev) => {
                const next = new URLSearchParams(prev)
                next.set('tab', item.id)
                return next
              }, { replace: true })
            }}
          >
            {item.label}
          </button>
        ))}
      </div>
      <p className="m3-basis-lead">报告里每个说法背后的证据、方案对比和中间产物。</p>
      {tab === 'evidence' && <EvidenceView taskId={taskId} />}
      {tab === 'comparison' && <ComparisonView taskId={taskId} />}
      {tab === 'artifacts' && <ResearchArtifactsView taskId={taskId} />}
    </div>
  )
}
