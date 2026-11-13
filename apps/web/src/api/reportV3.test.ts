import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { createElement, type ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { artifactKeys } from './artifacts'
import { reportKeys } from './report'
import {
  createRegenerationPlan,
  approveRegenerationPlan,
  approveReportRecovery,
  confirmReportSnapshot,
  decideReportRecovery,
  submitDecision,
  fetchReportProgress,
  fetchReportEvidenceIndex,
  fetchReportQuality,
  fetchReportVersion,
  fetchReportVersions,
  regenerateReportSection,
  reportV3Keys,
  useConfirmReportSnapshot,
  useReportEvidenceIndex,
  useRegenerateReportSection,
  useReportVersions,
} from './reportV3'
import { taskKeys } from './tasks'
import type { ActionDescriptor, ReportRecoveryAction, ReportSnapshot } from '@/types'

const taskId = 'task /?#'

function mockJson(body: unknown, status = 200) {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json(body, { status }))
}

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
}

function makeWrapper(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: queryClient }, children)
  }
}

describe('Report V3 HTTP API', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('previews and approves exact independent identities without calling regeneration', async () => {
    const plan = { id: 'plan /1', fingerprint: 'fp', status: 'proposed', proposed_budget: { max_logical_calls: 26, max_transport_attempts: 52, max_wall_seconds: 1200 } } as import('@/types').RegenerationPlan
    const payload = { base_version: 3, artifact_base_version: 2, target_kind: 'artifact' as const, target_key: 'method_assessment', feedback: 'Clarify limits', idempotency_key: 'preview-1' }
    mockJson(plan)
    expect(await createRegenerationPlan(taskId, payload)).toEqual(plan)
    expect(fetch).toHaveBeenLastCalledWith('/api/tasks/task%20%2F%3F%23/report/regeneration-plans', expect.objectContaining({ method: 'POST', body: JSON.stringify(payload) }))
    mockJson({ ...plan, status: 'approved' })
    await approveRegenerationPlan(taskId, plan, 'approve-1')
    expect(fetch).toHaveBeenLastCalledWith('/api/tasks/task%20%2F%3F%23/report/regeneration-plans/plan%20%2F1/approve', expect.objectContaining({ method: 'POST', body: JSON.stringify({ expected_fingerprint: 'fp', approved_budget: plan.proposed_budget, idempotency_key: 'approve-1', acknowledge_possible_duplicate_charge: false }) }))
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('reads report versions, an exact snapshot, and latest quality', async () => {
    mockJson([])
    await fetchReportVersions(taskId)
    expect(fetch).toHaveBeenLastCalledWith('/api/tasks/task%20%2F%3F%23/report/versions', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    })

    mockJson({ version: 4 })
    await fetchReportVersion(taskId, 4)
    expect(fetch).toHaveBeenLastCalledWith('/api/tasks/task%20%2F%3F%23/report/versions/4', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    })

    mockJson({ aggregate_score: 80 })
    await fetchReportQuality(taskId)
    expect(fetch).toHaveBeenLastCalledWith('/api/tasks/task%20%2F%3F%23/report/quality', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    })

    mockJson({ status: 'running', phase: 'section_writing' })
    await fetchReportProgress(taskId)
    expect(fetch).toHaveBeenLastCalledWith('/api/tasks/task%20%2F%3F%23/report/progress', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    })
    expect(reportV3Keys.progress(taskId)).toEqual(['report-v3', taskId, 'progress'])
  })

  it('keeps reader metadata optional for snapshots created before reader-ready reports', () => {
    const legacySnapshot: ReportSnapshot = {
      id: 'snapshot-legacy', task_id: taskId, version: 1, schema_version: '1.0',
      report_template: 'report-v3', artifact_references: [], sections: [], markdown: '',
      pending_warnings: [], dependency_warnings: [], status: 'draft', quality_evaluation_id: null,
      provenance: {
        renderer_name: 'renderer', renderer_version: '1', source_fingerprint: 'source',
        generation_reason: 'workflow', model_profile_id: null,
      },
      created_at: '2026-07-14T00:00:00Z', confirmed_at: null, supersedes_id: null,
    }

    expect(legacySnapshot.reader_ready).toBeUndefined()
    expect(legacySnapshot.conclusion_status).toBeUndefined()
  })

  it('reads the evidence index pinned to the exact report version', async () => {
    mockJson({ task_id: taskId, report_version: 4, snapshot_id: 'snapshot-4', items: [], prior_versions: [3], later_versions: [] })

    await fetchReportEvidenceIndex(taskId, 4)

    expect(fetch).toHaveBeenLastCalledWith(
      '/api/tasks/task%20%2F%3F%23/report/versions/4/evidence-index',
      {
        headers: { 'Content-Type': 'application/json' },
        signal: expect.any(AbortSignal),
      },
    )
    expect(reportV3Keys.evidenceIndex(taskId, 4)).toEqual([
      'report-v3', taskId, 'version', 4, 'evidence-index',
    ])
  })

  it('regenerates a canonical section with the exact feedback envelope', async () => {
    const payload = {
      base_version: 4,
      feedback: 'Clarify the evidence conflict.',
      idempotency_key: 'section:gaps:request-1',
    }
    mockJson({ artifact: { artifact_type: 'evidence_map' } })

    await regenerateReportSection(taskId, 'gaps_and_contradictions', payload)

    expect(fetch).toHaveBeenCalledWith(
      '/api/tasks/task%20%2F%3F%23/report/sections/gaps_and_contradictions/regenerate',
      {
        headers: { 'Content-Type': 'application/json' },
        signal: expect.any(AbortSignal),
        method: 'POST',
        body: JSON.stringify(payload),
      },
    )
  })

  it('confirms the selected snapshot version explicitly', async () => {
    mockJson({ task_id: taskId, status: 'DONE' })

    await confirmReportSnapshot(taskId, 4)

    expect(fetch).toHaveBeenCalledWith('/api/tasks/task%20%2F%3F%23/confirm-report', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
      method: 'POST',
      body: JSON.stringify({ snapshot_version: 4 }),
    })
  })

  it('cannot enable report reads without a task ID', async () => {
    const queryClient = makeQueryClient()
    renderHook(() => useReportVersions(undefined, { enabled: true }), {
      wrapper: makeWrapper(queryClient),
    })

    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    expect(fetch).not.toHaveBeenCalled()
  })

  it('does not read an evidence index without both a task and exact positive version', async () => {
    const queryClient = makeQueryClient()
    renderHook(() => useReportEvidenceIndex(undefined, undefined, { enabled: true }), {
      wrapper: makeWrapper(queryClient),
    })
    renderHook(() => useReportEvidenceIndex(taskId, Number.NaN, { enabled: true }), {
      wrapper: makeWrapper(queryClient),
    })

    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    expect(fetch).not.toHaveBeenCalled()
  })
})

describe('Report V3 mutation cache scope', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('invalidates the returned section owner and report summaries after regeneration', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData(artifactKeys.index(taskId), [])
    queryClient.setQueryData(artifactKeys.detail(taskId, 'evidence_map'), {})
    queryClient.setQueryData(artifactKeys.versions(taskId, 'evidence_map'), [])
    queryClient.setQueryData(artifactKeys.detail(taskId, 'decision_memo'), {})
    queryClient.setQueryData(reportV3Keys.versions(taskId), [])
    queryClient.setQueryData(reportV3Keys.version(taskId, 4), {})
    queryClient.setQueryData(reportV3Keys.quality(taskId), {})
    mockJson({ artifact: { artifact_type: 'evidence_map' } })
    const { result } = renderHook(() => useRegenerateReportSection(), {
      wrapper: makeWrapper(queryClient),
    })

    await act(async () => {
      await result.current.mutateAsync({
        taskId,
        sectionKey: 'gaps_and_contradictions',
        payload: {
          base_version: 4,
          feedback: 'Clarify the evidence conflict.',
          idempotency_key: 'section:gaps:request-1',
        },
      })
    })

    expect(queryClient.getQueryState(artifactKeys.index(taskId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(artifactKeys.detail(taskId, 'evidence_map'))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(artifactKeys.versions(taskId, 'evidence_map'))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(artifactKeys.detail(taskId, 'decision_memo'))?.isInvalidated).toBe(false)
    expect(queryClient.getQueryState(reportV3Keys.versions(taskId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(reportV3Keys.quality(taskId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(reportV3Keys.version(taskId, 4))?.isInvalidated).toBe(false)
  })

  it('invalidates task and report resources only after confirmation succeeds', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData(taskKeys.detail(taskId), {})
    queryClient.setQueryData(reportKeys.detail(taskId), {})
    queryClient.setQueryData(reportV3Keys.versions(taskId), [])
    queryClient.setQueryData(reportV3Keys.version(taskId, 4), {})
    queryClient.setQueryData(reportV3Keys.quality(taskId), {})
    queryClient.setQueryData(artifactKeys.index(taskId), [])
    mockJson({ task_id: taskId, status: 'DONE' })
    const { result } = renderHook(() => useConfirmReportSnapshot(), {
      wrapper: makeWrapper(queryClient),
    })

    await act(async () => {
      await result.current.mutateAsync({ taskId, snapshotVersion: 4 })
    })

    expect(queryClient.getQueryState(taskKeys.detail(taskId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(reportKeys.detail(taskId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(reportV3Keys.versions(taskId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(reportV3Keys.version(taskId, 4))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(reportV3Keys.quality(taskId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(artifactKeys.index(taskId))?.isInvalidated).toBe(false)
  })
})

describe('report recovery duplicate-charge acknowledgement', () => {
  const recovery = {
    interrupt_id: 'interrupt-1',
    expected_plan_version: 3,
    expected_manifest_fingerprint: 'sha256:frozen',
    requires_unknown_charge_ack: false,
  }

  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  async function postedAcknowledge(
    action: ReportRecoveryAction,
    requiresUnknownChargeAck: boolean,
    chargeAcknowledged = false,
  ): Promise<boolean> {
    mockJson({ task_status: 'RUNNING', requires_explicit_execute: true })
    await decideReportRecovery(
      taskId,
      { ...recovery, requires_unknown_charge_ack: requiresUnknownChargeAck },
      action,
      chargeAcknowledged,
    )
    const init = vi.mocked(fetch).mock.calls.at(-1)?.[1]
    const body = JSON.parse(String(init && 'body' in init ? init.body : '')) as {
      acknowledge_possible_duplicate_charge: boolean
      idempotency_key: string
      approved_budget?: { max_logical_calls: number; max_transport_attempts: number; max_wall_seconds: number }
    }
    expect(body.idempotency_key).toBe('recovery-interrupt-1')
    if (action === 'approve_retry' || action === 'choose_bounded_report') {
      expect(body.approved_budget).toEqual({
        max_logical_calls: 24,
        max_transport_attempts: 48,
        max_wall_seconds: 1200,
      })
    }
    return body.acknowledge_possible_duplicate_charge
  }

  it('sends false when the backend does not require a charge acknowledgement', async () => {
    expect(await postedAcknowledge('approve_retry', false, true)).toBe(false)
  })

  it('sends false when a charge acknowledgement is required but the user has not checked it', async () => {
    expect(await postedAcknowledge('approve_retry', true, false)).toBe(false)
    expect(await postedAcknowledge('choose_bounded_report', true, false)).toBe(false)
  })

  it('sends true only when the backend requires acknowledgement and the user checked it', async () => {
    expect(await postedAcknowledge('approve_retry', true, true)).toBe(true)
    expect(await postedAcknowledge('choose_bounded_report', true, true)).toBe(true)
  })

  it('never acknowledges a duplicate charge for replan or reject', async () => {
    expect(await postedAcknowledge('request_replan', true, true)).toBe(false)
    expect(await postedAcknowledge('reject', true, true)).toBe(false)
  })

  it('approveReportRecovery follows the same acknowledgement rule', async () => {
    mockJson({ task_status: 'RUNNING', requires_explicit_execute: true })
    await approveReportRecovery(taskId, { ...recovery, requires_unknown_charge_ack: true }, false)
    const unchecked = JSON.parse(String(vi.mocked(fetch).mock.calls.at(-1)?.[1]?.body)) as {
      acknowledge_possible_duplicate_charge: boolean
    }
    expect(unchecked.acknowledge_possible_duplicate_charge).toBe(false)

    mockJson({ task_status: 'RUNNING', requires_explicit_execute: true })
    await approveReportRecovery(taskId, { ...recovery, requires_unknown_charge_ack: true }, true)
    const checked = JSON.parse(String(vi.mocked(fetch).mock.calls.at(-1)?.[1]?.body)) as {
      acknowledge_possible_duplicate_charge: boolean
      approved_budget: { max_logical_calls: number; max_transport_attempts: number; max_wall_seconds: number }
    }
    expect(checked.acknowledge_possible_duplicate_charge).toBe(true)
    expect(checked.approved_budget).toEqual({
      max_logical_calls: 24,
      max_transport_attempts: 48,
      max_wall_seconds: 1200,
    })
  })
})

describe('report recovery descriptor budget', () => {
  const recovery = {
    interrupt_id: 'interrupt-1',
    expected_plan_version: 3,
    expected_manifest_fingerprint: 'sha256:frozen',
    requires_unknown_charge_ack: true,
  }
  const suggested = {
    max_logical_calls: 1,
    max_transport_attempts: 3,
    max_wall_seconds: 90,
  }
  const paidDescriptor: ActionDescriptor = {
    action: 'approve_retry',
    decision_token: 'signed-token',
    requires: ['budget', 'charge_ack'],
    suggested_budget: suggested,
    charge_ack_message: '上一次模型调用结果未知，可能已经计费；继续可能产生重复费用。',
  }

  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  async function postedBody(
    descriptor: ActionDescriptor,
    chargeAcknowledged: boolean,
  ): Promise<{
    acknowledge_possible_duplicate_charge: boolean
    approved_budget?: { max_logical_calls: number; max_transport_attempts: number; max_wall_seconds: number }
    decision_token?: string
  }> {
    mockJson({ task_status: 'RUNNING', requires_explicit_execute: true })
    await decideReportRecovery(taskId, recovery, descriptor.action, chargeAcknowledged, descriptor)
    const init = vi.mocked(fetch).mock.calls.at(-1)?.[1]
    return JSON.parse(String(init && 'body' in init ? init.body : '')) as {
      acknowledge_possible_duplicate_charge: boolean
      approved_budget?: { max_logical_calls: number; max_transport_attempts: number; max_wall_seconds: number }
      decision_token?: string
    }
  }

  it('posts the descriptor suggested budget and does not send the token', async () => {
    const body = await postedBody({ ...paidDescriptor, requires: ['budget'] }, true)
    expect(body.approved_budget).toEqual(suggested)
    expect(body.acknowledge_possible_duplicate_charge).toBe(false)
    expect(body.decision_token).toBeUndefined()
  })

  it('acknowledges a duplicate charge only when the descriptor requires it and the user checked it', async () => {
    const unchecked = await postedBody(paidDescriptor, false)
    expect(unchecked.acknowledge_possible_duplicate_charge).toBe(false)
    expect(unchecked.approved_budget).toEqual(suggested)

    const checked = await postedBody(paidDescriptor, true)
    expect(checked.acknowledge_possible_duplicate_charge).toBe(true)
    expect(checked.approved_budget).toEqual(suggested)
  })

  it('falls back to the constant budget when the descriptor requires a budget but suggests none', async () => {
    const body = await postedBody({ ...paidDescriptor, requires: ['budget'], suggested_budget: null }, false)
    expect(body.approved_budget).toEqual({
      max_logical_calls: 24,
      max_transport_attempts: 48,
      max_wall_seconds: 1200,
    })
    expect(body.acknowledge_possible_duplicate_charge).toBe(false)
  })
})

describe('submitDecision', () => {
  const descriptor: ActionDescriptor = {
    action: 'approve_retry',
    decision_token: 'signed-token',
    requires: ['budget', 'charge_ack'],
    suggested_budget: {
      max_logical_calls: 1,
      max_transport_attempts: 3,
      max_wall_seconds: 90,
    },
  }

  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('posts only the token, action, and the user inputs', async () => {
    mockJson({ execution_started: false })
    await submitDecision(taskId, descriptor, { chargeAck: false })
    const init = vi.mocked(fetch).mock.calls.at(-1)?.[1]
    const body = JSON.parse(String(init && 'body' in init ? init.body : '')) as Record<string, unknown>
    expect(vi.mocked(fetch).mock.calls.at(-1)?.[0]).toContain('/decisions')
    expect(body).toEqual({
      decision_token: 'signed-token',
      action: 'approve_retry',
      charge_ack: false,
      start_execution: false,
      budget: descriptor.suggested_budget,
    })
    expect(body).not.toHaveProperty('interrupt_id')
    expect(body).not.toHaveProperty('acknowledge_possible_duplicate_charge')
  })

  it('sends charge_ack only when the descriptor requires it and the user checked it', async () => {
    mockJson({ execution_started: false })
    await submitDecision(taskId, descriptor, { chargeAck: true, startExecution: true })
    const checked = JSON.parse(String(vi.mocked(fetch).mock.calls.at(-1)?.[1]?.body)) as {
      charge_ack: boolean
      start_execution: boolean
    }
    expect(checked.charge_ack).toBe(true)
    expect(checked.start_execution).toBe(true)

    mockJson({ execution_started: false })
    await submitDecision(taskId, { ...descriptor, requires: ['budget'] }, { chargeAck: true })
    const ignored = JSON.parse(String(vi.mocked(fetch).mock.calls.at(-1)?.[1]?.body)) as {
      charge_ack: boolean
    }
    expect(ignored.charge_ack).toBe(false)
  })
})
