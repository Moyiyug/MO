import { describe, expect, it } from 'vitest'

import type { PlanGenerationStatus } from '@/types/plan'

import { derivePlanLoadState, type PlanLoadInput } from './planLoadState'

function generation(state: PlanGenerationStatus['state'], extra: Partial<PlanGenerationStatus> = {}): PlanGenerationStatus {
  return { task_id: 't', task_status: 'PLANNING', state, has_plan: state === 'ready', ...extra }
}

function input(extra: Partial<PlanLoadInput>): PlanLoadInput {
  return {
    hasPlan: false,
    planNotFound: true,
    planError: false,
    generation: undefined,
    taskStatus: 'PLANNING',
    waitedMs: 0,
    autoStartAttempted: false,
    ...extra,
  }
}

describe('derivePlanLoadState', () => {
  it('shows the plan once it exists', () => {
    expect(derivePlanLoadState(input({ hasPlan: true, generation: generation('running') }))).toBe('plan')
  })

  it('a 404 with generation running is generating, then slow after 30 s, then timeout after 120 s', () => {
    expect(derivePlanLoadState(input({ generation: generation('running', { elapsed_seconds: 3 }) }))).toBe('generating')
    expect(derivePlanLoadState(input({ generation: generation('running'), waitedMs: 31_000 }))).toBe('slow')
    expect(derivePlanLoadState(input({ generation: generation('running'), waitedMs: 121_000 }))).toBe('timeout')
    // the server's elapsed time counts too (page opened late)
    expect(derivePlanLoadState(input({ generation: generation('running', { elapsed_seconds: 130 }) }))).toBe('timeout')
  })

  it('a 404 with nothing running is not "generating": the page starts it once', () => {
    expect(derivePlanLoadState(input({ generation: generation('idle') }))).toBe('starting')
    expect(derivePlanLoadState(input({ generation: generation('idle'), autoStartAttempted: true, waitedMs: 40_000 }))).toBe('not_started')
  })

  it('never auto-starts a task outside PLANNING; shows not_started with an action', () => {
    expect(derivePlanLoadState(input({ generation: generation('idle', { task_status: 'FAILED' }), taskStatus: 'FAILED' }))).toBe('not_started')
  })

  it('reports a failed run instead of spinning', () => {
    expect(derivePlanLoadState(input({ generation: generation('failed', { error: 'boom' }) }))).toBe('failed')
  })

  it('even an unanswered status read stops spinning after 120 s', () => {
    expect(derivePlanLoadState(input({ planNotFound: false, waitedMs: 5_000 }))).toBe('loading')
    expect(derivePlanLoadState(input({ planNotFound: false, waitedMs: 125_000 }))).toBe('timeout')
  })

  it('other plan errors are errors', () => {
    expect(derivePlanLoadState(input({ planNotFound: false, planError: true }))).toBe('error')
  })
})
