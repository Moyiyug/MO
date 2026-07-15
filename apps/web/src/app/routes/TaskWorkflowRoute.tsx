import { useParams } from 'react-router-dom'

import { WorkflowView } from '@/features/workflow/WorkflowView'

export function TaskWorkflowRoute() {
  const { taskId } = useParams<{ taskId: string }>()
  if (!taskId) throw new Response('Task not found', { status: 404 })
  return <WorkflowView taskId={taskId} />
}
