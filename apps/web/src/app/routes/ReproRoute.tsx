import { useParams } from 'react-router-dom'

import { ReproHome } from '@/features/repro/ReproHome'
import { ReproWorkbench } from '@/features/repro/ReproWorkbench'

export function ReproRoute() {
  const { runId } = useParams()
  return runId ? <ReproWorkbench key={runId} runId={runId} /> : <ReproHome />
}
