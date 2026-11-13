import { useSearchParams } from 'react-router-dom'
import { useState } from 'react'
import { BasisNavigation, type BasisTab } from './BasisNavigation'

import { ComparisonView } from '@/features/comparison/ComparisonView'
import { EvidenceView } from '@/features/evidence/EvidenceView'
import { ResearchArtifactsView } from '@/features/research-artifacts/ResearchArtifactsView'

export type { BasisTab } from './BasisNavigation'

function parseBasisTab(value: string | null): BasisTab {
  if (value === 'evidence' || value === 'comparison' || value === 'artifacts') return value
  return 'evidence'
}

export function BasisView({ taskId }: { taskId: string }) {
  const [params] = useSearchParams()
  const tab = parseBasisTab(params.get('tab'))
  const [visited, setVisited] = useState<BasisTab[]>([tab])
  const panels = [...new Set([...visited, tab])]

  return (
    <div className="m3-basis min-w-0">
      <h1 className="sr-only">依据</h1>
      <BasisNavigation taskId={taskId} active={tab} onSelect={(next) => setVisited((old) => [...new Set([...old, tab, next])])} />
      {panels.map((panel) => <div key={panel} hidden={tab !== panel}>
        {panel === 'evidence' && <EvidenceView taskId={taskId} embedded />}
        {panel === 'comparison' && <ComparisonView taskId={taskId} embedded />}
        {panel === 'artifacts' && <ResearchArtifactsView taskId={taskId} embedded active={tab === panel} />}
      </div>)}
    </div>
  )
}
