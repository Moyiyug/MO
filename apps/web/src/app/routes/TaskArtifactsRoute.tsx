import { useParams } from 'react-router-dom'

import { ResearchArtifactsView } from '@/features/research-artifacts/ResearchArtifactsView'

export function TaskArtifactsRoute() {
  const { taskId } = useParams<{ taskId: string }>()
  if (!taskId) throw new Response('Task not found', { status: 404 })
  return <ResearchArtifactsView taskId={taskId} />
}
