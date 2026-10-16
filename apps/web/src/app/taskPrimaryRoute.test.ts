import { beforeEach, describe, expect, it, vi } from 'vitest'

import { fetchTask } from '@/api/tasks'
import type { TaskResponse } from '@/types/task'

import { taskCanonicalLoader } from './routeLoaders'
import { getTaskPrimaryRoute } from './taskPrimaryRoute'

vi.mock('@/api/tasks', () => ({
  fetchTask: vi.fn(),
}))

const task = (status: TaskResponse['status']): TaskResponse => ({
  task_id: 't1',
  goal: 'g',
  status,
  repo_urls: [],
  paper_urls: [],
  output_language: 'zh',
  template: null,
  permissions: {
    allow_web_search: false,
    allow_repo_clone: true,
    allow_smoke_test: false,
    allow_dependency_install: false,
    has_gpu: false,
    max_runtime_minutes: 30,
  },
  created_at: '2026-07-13T00:00:00Z',
  updated_at: '2026-07-13T00:00:00Z',
})

describe('getTaskPrimaryRoute', () => {
  it.each([
    ['CREATED', '/tasks/t1/plan'],
    ['PLANNING', '/tasks/t1/plan'],
    ['WAITING_USER_CLARIFICATION', '/tasks/t1/plan'],
    ['WAITING_USER_APPROVAL', '/tasks/t1/plan'],
    ['PLAN_APPROVED', '/tasks/t1/workflow'],
    ['EXECUTING', '/tasks/t1/workflow'],
    ['REPLANNING', '/tasks/t1/plan'],
    ['REPORT_DRAFT', '/tasks/t1/report'],
    ['REVIEW_REQUIRED', '/tasks/t1/report'],
    ['DONE', '/tasks/t1/report'],
    ['FAILED', '/tasks/t1/workflow'],
  ] as const)('%s maps to %s', (status, expected) => {
    expect(getTaskPrimaryRoute(task(status))).toBe(expected)
  })

  it('keeps a paused report on the workflow page', () => {
    expect(
      getTaskPrimaryRoute({
        ...task('WAITING_USER_APPROVAL'),
        blocking: { kind: 'report_recovery', node: 'report_writer' },
      }),
    ).toBe('/tasks/t1/workflow')
  })
})

describe('taskCanonicalLoader', () => {
  beforeEach(() => {
    vi.mocked(fetchTask).mockReset()
  })

  it('redirects to the backend-status-driven canonical route', async () => {
    vi.mocked(fetchTask).mockResolvedValue(task('REPLANNING'))

    const response = await taskCanonicalLoader({ params: { taskId: 't1' } })

    expect(fetchTask).toHaveBeenCalledWith('t1')
    expect(response.status).toBe(302)
    expect(response.headers.get('Location')).toBe('/tasks/t1/plan')
  })

  it('encodes the backend task id in the canonical redirect', async () => {
    vi.mocked(fetchTask).mockResolvedValue({
      ...task('DONE'),
      task_id: 't/1',
    })

    const response = await taskCanonicalLoader({ params: { taskId: 'lookup-id' } })

    expect(fetchTask).toHaveBeenCalledWith('lookup-id')
    expect(response.headers.get('Location')).toBe('/tasks/t%2F1/report')
  })

  it('throws a 404 response when taskId is missing', async () => {
    await expect(taskCanonicalLoader({ params: {} })).rejects.toMatchObject({
      status: 404,
    })
    expect(fetchTask).not.toHaveBeenCalled()
  })
})
