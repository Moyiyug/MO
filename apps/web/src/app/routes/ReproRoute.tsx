import { useLocation, useParams } from 'react-router-dom'

import { useFocusNewEntry } from '../navigationContext'
import { ReproHome } from '@/features/repro/ReproHome'
import { ReproWorkbench } from '@/features/repro/ReproWorkbench'

export function ReproRoute() {
  const { runId } = useParams()
  const { hash } = useLocation()
  useFocusNewEntry(hash, runId ? undefined : 'repro-url')
  return runId ? <ReproWorkbench key={runId} runId={runId} /> : <ReproHome />
}
