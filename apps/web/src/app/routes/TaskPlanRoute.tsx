import { useParams } from 'react-router-dom'

import { PlanReviewView } from '@/features/plan/PlanReviewView'

export function TaskPlanRoute() {
  const { taskId } = useParams<{ taskId: string }>()
  if (!taskId) throw new Response('Task not found', { status: 404 })
  return <PlanReviewView taskId={taskId} />
}
