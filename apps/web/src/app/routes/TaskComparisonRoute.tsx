import { useParams } from 'react-router-dom'

import { ComparisonView } from '@/features/comparison/ComparisonView'

export function TaskComparisonRoute() {
  const { taskId } = useParams<{ taskId: string }>()
  if (!taskId) throw new Response('Task not found', { status: 404 })
  return <ComparisonView taskId={taskId} />
}
