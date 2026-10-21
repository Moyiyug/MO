import type { PlanGenerationStatus } from '@/types/plan'

/** After this long without a plan the page says generation is slower than usual. */
export const PLAN_SLOW_AFTER_MS = 30_000
/** After this long without a plan the page stops showing a spinner and offers retry. */
export const PLAN_TIMEOUT_AFTER_MS = 120_000

export type PlanLoadState =
  | 'plan' // a plan is loaded
  | 'error' // reading the plan failed for another reason than 404
  | 'loading' // first reads in flight
  | 'starting' // nothing generating yet; the page is about to start it (once)
  | 'generating' // generation is running
  | 'slow' // running for more than 30 s
  | 'timeout' // nothing after 120 s: stop spinning, offer retry
  | 'failed' // the last generation run failed
  | 'not_started' // no plan, nothing running, and the page will not start one by itself

export interface PlanLoadInput {
  hasPlan: boolean
  /** GET /plan answered 404 */
  planNotFound: boolean
  /** GET /plan failed with something other than 404 */
  planError: boolean
  generation: PlanGenerationStatus | undefined
  taskStatus: string | undefined
  /** how long this page has been waiting for a plan */
  waitedMs: number
  /** the page already asked the backend to start generation once */
  autoStartAttempted: boolean
}

const AUTO_STARTABLE = new Set(['PLANNING', 'REPLANNING'])

export function canAutoStart(taskStatus: string | undefined): boolean {
  return AUTO_STARTABLE.has(taskStatus ?? '')
}

/**
 * Before: every GET /plan 404 meant "still generating" and the page polled forever, even when
 * nothing had started generation (a task the Agent created). Now 404 is resolved against the
 * backend's plan-generation state, and the 30 s / 120 s marks apply to every waiting state.
 */
export function derivePlanLoadState(input: PlanLoadInput): PlanLoadState {
  if (input.hasPlan) return 'plan'
  if (input.planError) return 'error'
  const generation = input.generation
  if (generation?.state === 'failed') return 'failed'
  if (generation?.state === 'idle') {
    if (!input.autoStartAttempted && canAutoStart(input.taskStatus)) return 'starting'
    if (!canAutoStart(input.taskStatus)) return 'not_started'
    // the page already asked once and the backend still reports nothing running
    return input.waitedMs >= PLAN_SLOW_AFTER_MS ? 'not_started' : 'starting'
  }
  const serverElapsedMs =
    generation?.state === 'running' && typeof generation.elapsed_seconds === 'number'
      ? generation.elapsed_seconds * 1000
      : 0
  const waited = Math.max(input.waitedMs, serverElapsedMs)
  if (waited >= PLAN_TIMEOUT_AFTER_MS) return 'timeout'
  if (!input.planNotFound || generation === undefined) return 'loading'
  if (waited >= PLAN_SLOW_AFTER_MS) return 'slow'
  // running, or ready while the plan read catches up
  return 'generating'
}
