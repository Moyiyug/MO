import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import type { TaskResponse } from '@/types'

import { TaskListItem } from './TaskListItem'

process.env.TZ = 'UTC'

const stamp = '2026-06-01T12:00:00Z'

const task: TaskResponse = {
  task_id: 'task-1',
  goal: 'Compare two methods',
  status: 'CREATED',
  repo_urls: ['https://github.com/owner/repo'],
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
  created_at: stamp,
  updated_at: stamp,
}

describe('TaskListItem UTC timestamps', () => {
  it('renders a Z timestamp with the same toLocaleString result', () => {
    const expected = new Date(stamp).toLocaleString('zh-CN', {
      dateStyle: 'medium',
      timeStyle: 'short',
    })
    render(
      <MemoryRouter>
        <TaskListItem task={task} isRerunning={false} isDeleting={false} onRerun={() => undefined} onDelete={() => undefined} />
      </MemoryRouter>,
    )
    expect(new Date(stamp).getTime()).toBe(Date.UTC(2026, 5, 1, 12, 0, 0))
    expect(screen.getByText(`创建于 ${expected}`)).toBeInTheDocument()
    expect(screen.getByText(`最近活动 ${expected}`)).toBeInTheDocument()
  })
})
