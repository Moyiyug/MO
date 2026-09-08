import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { createElement, type ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { artifactKeys } from './artifacts'
import { reportKeys } from './report'
import {
  confirmReportSnapshot,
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
import type { ReportSnapshot } from '@/types'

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
