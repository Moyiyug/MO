import { redirect } from 'react-router-dom'

import { fetchTask } from '@/api/tasks'

import { getTaskPrimaryRoute } from './taskPrimaryRoute'

interface TaskCanonicalLoaderArgs {
  params: {
    taskId?: string
  }
}

export async function taskCanonicalLoader({
  params,
}: TaskCanonicalLoaderArgs): Promise<Response> {
  if (!params.taskId) {
    throw new Response('Task not found', { status: 404 })
  }

  const task = await fetchTask(params.taskId)
  return redirect(getTaskPrimaryRoute(task))
}
