import { describe, expect, it } from 'vitest'

import { routePaths } from '@/app/routePaths'
import type { TaskResponse } from '@/types/task'

import {
  TASK_STAGES,
  getTaskStageState,
  type TaskStageAvailability,
} from './taskStageState'

const AVAILABLE: TaskStageAvailability = {
  artifacts: true,
  evidence: true,
  comparison: true,
  report: true,
}

const task = (status: TaskResponse['status']): TaskResponse => ({
  task_id: 'task/1',
  goal: 'Compare research methods',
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

describe('getTaskStageState', () => {
  it('keeps the canonical Plan to Report order and routePaths links', () => {
    const stages = getTaskStageState(task('PLANNING'), AVAILABLE)

    expect(TASK_STAGES.map(({ id }) => id)).toEqual([
      'plan',
      'workflow',
      'report',
      'basis',
    ])
    expect(stages.map(({ href }) => href)).toEqual(
      (['plan', 'workflow', 'report', 'basis'] as const).map((id) =>
        routePaths.tasks.section('task/1', id),
      ),
    )
  })

  it.each([
    ['PLANNING', 'plan'],
    ['EXECUTING', 'workflow'],
    ['REPORT_DRAFT', 'report'],
  ] as const)('projects %s onto the %s stage', (status, activeStage) => {
    const stages = getTaskStageState(task(status), AVAILABLE)

    expect(stages.filter(({ active }) => active).map(({ id }) => id)).toEqual([
      activeStage,
    ])
  })

  it('disables unavailable resource stages without mutating backend task state', () => {
    const currentTask = task('EXECUTING')
    const snapshot = structuredClone(currentTask)
    const stages = getTaskStageState(currentTask, {
      artifacts: false,
      evidence: true,
      comparison: false,
      report: false,
    })

    expect(
      stages
        .filter(({ available }) => !available)
        .map(({ id }) => id),
    ).toEqual(['report'])
    expect(currentTask).toEqual(snapshot)
  })

  it('keeps Workflow open while a report recovery is waiting', () => {
    const stages = getTaskStageState(
      {
        ...task('WAITING_USER_APPROVAL'),
        blocking: { kind: 'report_recovery', node: 'report_writer' },
      },
      AVAILABLE,
    )

    expect(stages.find(({ id }) => id === 'workflow')).toMatchObject({
      active: true,
      available: true,
      progress: 'current',
    })
    expect(stages.find(({ id }) => id === 'plan')).toMatchObject({
      available: true,
      blocked: false,
      progress: 'completed',
    })
  })

  it('marks Plan blocked while backend approval is waiting', () => {
    const stages = getTaskStageState(task('WAITING_USER_APPROVAL'), AVAILABLE)

    expect(stages.find(({ id }) => id === 'plan')).toMatchObject({
      active: true,
      available: true,
      blocked: true,
    })
    expect(stages.filter(({ blocked }) => blocked)).toHaveLength(1)
  })

  it.each([
    'CREATED',
    'PLANNING',
    'WAITING_USER_CLARIFICATION',
    'WAITING_USER_APPROVAL',
    'REPLANNING',
  ] as const)('keeps Workflow unavailable while %s is still in Plan', (status) => {
    const stages = getTaskStageState(task(status), AVAILABLE)

    expect(stages.find(({ id }) => id === 'plan')).toMatchObject({
      active: true,
      available: true,
      progress: 'current',
    })
    expect(stages.find(({ id }) => id === 'workflow')).toMatchObject({
      active: false,
      available: false,
      progress: 'upcoming',
    })
  })

  it('distinguishes completed, current, and upcoming stages', () => {
    const stages = getTaskStageState(task('EXECUTING'), AVAILABLE)

    expect(stages.find(({ id }) => id === 'plan')).toMatchObject({
      progress: 'completed',
      available: true,
    })
    expect(stages.find(({ id }) => id === 'workflow')).toMatchObject({
      progress: 'current',
      available: true,
    })
    expect(stages.find(({ id }) => id === 'report')).toMatchObject({
      progress: 'upcoming',
      available: true,
    })
  })

  it('does not call an unavailable resource completed after reaching Report', () => {
    const stages = getTaskStageState(task('REPORT_DRAFT'), {
      artifacts: false,
      evidence: false,
      comparison: false,
      report: true,
    })

    expect(stages.find(({ id }) => id === 'basis')).toMatchObject({
      progress: 'unavailable',
      available: false,
    })
    expect(stages.find(({ id }) => id === 'report')).toMatchObject({
      progress: 'current',
      active: true,
    })
  })

  it('highlights the visited section instead of the canonical stage', () => {
    const stages = getTaskStageState(
      task('FAILED'),
      AVAILABLE,
      '/tasks/task%2F1/plan',
    )

    expect(stages.filter(({ active }) => active).map(({ id }) => id)).toEqual([
      'plan',
    ])
    expect(stages.find(({ id }) => id === 'plan')).toMatchObject({
      active: true,
      progress: 'completed',
      available: true,
    })
    expect(stages.find(({ id }) => id === 'workflow')).toMatchObject({
      active: false,
      progress: 'current',
    })
  })

  it('highlights the parent stage for nested report routes', () => {
    const stages = getTaskStageState(
      task('REPORT_DRAFT'),
      AVAILABLE,
      '/tasks/task%2F1/report/conclusion',
    )

    expect(stages.filter(({ active }) => active).map(({ id }) => id)).toEqual([
      'report',
    ])
  })

  it('falls back to the canonical stage when no pathname is provided', () => {
    const stages = getTaskStageState(task('FAILED'), AVAILABLE)

    expect(stages.filter(({ active }) => active).map(({ id }) => id)).toEqual([
      'workflow',
    ])
  })

  it.each(['evidence', 'comparison', 'artifacts', 'basis'] as const)(
    'highlights basis while the URL is on /%s',
    (segment) => {
      const stages = getTaskStageState(
        task('DONE'),
        AVAILABLE,
        routePaths.tasks.section('task/1', segment),
      )

      expect(stages.find(({ id }) => id === 'basis')).toMatchObject({ active: true })
      expect(stages.filter(({ id }) => id !== 'basis').every(({ active }) => !active)).toBe(true)
    },
  )

  it('keeps report and basis closed while the task is still planning', () => {
    const stages = getTaskStageState(task('PLANNING'), AVAILABLE)

    expect(stages.find(({ id }) => id === 'report')).toMatchObject({ available: false })
    expect(stages.find(({ id }) => id === 'basis')).toMatchObject({ available: false })
  })

  it('opens all four stages when the task is done and every resource exists', () => {
    const stages = getTaskStageState(task('DONE'), AVAILABLE)

    expect(stages.map(({ id }) => id)).toEqual(['plan', 'workflow', 'report', 'basis'])
    expect(stages.every(({ available }) => available)).toBe(true)
  })
})
