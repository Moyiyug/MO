import { useParams } from 'react-router-dom'

import { EvidenceView } from '@/features/evidence/EvidenceView'

export function TaskEvidenceRoute() {
  const { taskId } = useParams<{ taskId: string }>()
  if (!taskId) throw new Response('Task not found', { status: 404 })
  return <EvidenceView taskId={taskId} />
}
