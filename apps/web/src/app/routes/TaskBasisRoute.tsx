import { useParams } from 'react-router-dom'

import { BasisView } from '@/features/basis/BasisView'

export function TaskBasisRoute() {
  const { taskId } = useParams<{ taskId: string }>()
  if (!taskId) throw new Response('Task not found', { status: 404 })
  return <BasisView taskId={taskId} />
}
