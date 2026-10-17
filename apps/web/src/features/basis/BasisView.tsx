import { useSearchParams } from 'react-router-dom'

import { SectionTabs } from '@/components/common/SectionTabs'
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
    <div className="min-w-0">
      <header className="mx-auto max-w-7xl px-0 pt-6">
        <h1 className="text-xl font-semibold">依据</h1>
        <p className="text-sm text-[var(--mo-ink-muted)]">报告里每个说法背后的证据、方案对比和中间产物。</p>
      </header>
      <SectionTabs
        className="mx-auto mt-4 max-w-7xl"
        tabs={BASIS_TABS}
        activeTab={tab}
        onTabChange={(id) => {
          setParams((prev) => {
            const next = new URLSearchParams(prev)
            next.set('tab', id)
            return next
          }, { replace: true })
        }}
      />
      {tab === 'evidence' && <EvidenceView taskId={taskId} />}
      {tab === 'comparison' && <ComparisonView taskId={taskId} />}
      {tab === 'artifacts' && <ResearchArtifactsView taskId={taskId} />}
    </div>
  )
}
