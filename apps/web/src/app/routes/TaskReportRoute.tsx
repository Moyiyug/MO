import { useParams } from 'react-router-dom'

import { ReportOverviewView } from '@/features/report/ReportOverviewView'

export function TaskReportRoute() {
  const { taskId } = useParams<{ taskId: string }>()
  if (!taskId) throw new Response('Task not found', { status: 404 })
  return <ReportOverviewView taskId={taskId} />
}
