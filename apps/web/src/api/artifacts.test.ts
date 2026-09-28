import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { createElement, type ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { MethodAssessment } from '../types/researchArtifact'
import {
  artifactKeys,
  compareArtifactVersions,
  fetchArtifact,
  fetchArtifactIndex,
  fetchArtifactVersions,
  regenerateArtifact,
  useArtifactIndex,
  useRegenerateArtifact,
} from './artifacts'
import { reportV3Keys } from './reportV3'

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

const legacyMethod: MethodAssessment = {
  method_id: 'method-1',
  name: 'Method one',
  conceptual_contribution: 'Contribution',
  empirical_support: 'Limited',
  implementation_maturity: 'Prototype',
  reproducibility: 'Static assessment',
  transferability: 'Unknown',
  limitations: ['Small benchmark'],
  comparison_evidence: [{ criterion: 'Quality', assessment: 'Promising', evidence_ids: ['ev-1'] }],
}

const currentMethod: MethodAssessment = {
  ...legacyMethod,
  repo_url: 'https://github.com/example/method-one',
  comparison_evidence: [
    {
      criterion: 'Quality',
      assessment: 'Promising',
      evidence_ids: ['ev-1'],
      claim_id: 'comparison-method-one',
    },
  ],
}

describe('ResearchArtifact HTTP API', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('accepts legacy and current method-assessment payloads', () => {
    expect(legacyMethod.repo_url).toBeUndefined()
    expect(legacyMethod.comparison_evidence[0].claim_id).toBeUndefined()
    expect(currentMethod.repo_url).toBe('https://github.com/example/method-one')
    expect(currentMethod.comparison_evidence[0].claim_id).toBe('comparison-method-one')
  })

  it('reads the artifact index with an encoded task ID', async () => {
    mockJson([])
    await expect(fetchArtifactIndex(taskId)).resolves.toEqual([])
    expect(fetch).toHaveBeenCalledWith('/api/tasks/task%20%2F%3F%23/artifacts', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    })
  })

  it('reads latest and exact artifact versions through distinct URLs', async () => {
    mockJson({ version: 3 })
    await fetchArtifact(taskId, 'decision_memo')
    expect(fetch).toHaveBeenLastCalledWith(
      '/api/tasks/task%20%2F%3F%23/artifacts/decision_memo',
      {
        headers: { 'Content-Type': 'application/json' },
        signal: expect.any(AbortSignal),
      },
    )

    mockJson({ version: 2 })
    await fetchArtifact(taskId, 'decision_memo', 2)
    expect(fetch).toHaveBeenLastCalledWith(
      '/api/tasks/task%20%2F%3F%23/artifacts/decision_memo?version=2',
      {
        headers: { 'Content-Type': 'application/json' },
        signal: expect.any(AbortSignal),
      },
    )
  })

  it('reads artifact history and a requested version comparison', async () => {
    mockJson([])
    await fetchArtifactVersions(taskId, 'evidence_map')
    expect(fetch).toHaveBeenLastCalledWith(
      '/api/tasks/task%20%2F%3F%23/artifacts/evidence_map/versions',
      {
        headers: { 'Content-Type': 'application/json' },
        signal: expect.any(AbortSignal),
      },
    )

    mockJson({ differences: [] })
    await compareArtifactVersions(taskId, 'evidence_map', 1, 3)
    expect(fetch).toHaveBeenLastCalledWith(
      '/api/tasks/task%20%2F%3F%23/artifacts/evidence_map/compare?from_version=1&to_version=3',
      {
        headers: { 'Content-Type': 'application/json' },
        signal: expect.any(AbortSignal),
      },
    )
  })

  it('sends feedback, base version, and caller idempotency key exactly', async () => {
    const payload = {
      base_version: 3,
      feedback: 'Address the missing benchmark.',
      idempotency_key: 'artifact:decision-memo:request-1',
    }
    mockJson({ artifact: { artifact_type: 'decision_memo' } })

    await regenerateArtifact(taskId, 'decision_memo', payload)

    expect(fetch).toHaveBeenCalledWith(
      '/api/tasks/task%20%2F%3F%23/artifacts/decision_memo/regenerate',
      {
        headers: { 'Content-Type': 'application/json' },
        signal: expect.any(AbortSignal),
        method: 'POST',
        body: JSON.stringify(payload),
      },
    )
  })

  it('cannot enable artifact reads without a task ID', async () => {
    const queryClient = makeQueryClient()
    renderHook(() => useArtifactIndex(undefined, { enabled: true }), {
      wrapper: makeWrapper(queryClient),
    })

    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    expect(fetch).not.toHaveBeenCalled()
  })
})

describe('ResearchArtifact mutation cache scope', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('invalidates only the regenerated type, artifact index, and report summaries', async () => {
    const queryClient = makeQueryClient()
    const targetType = 'decision_memo' as const
    queryClient.setQueryData(artifactKeys.index(taskId), [])
    queryClient.setQueryData(artifactKeys.detail(taskId, targetType), { version: 3 })
    queryClient.setQueryData(artifactKeys.detail(taskId, targetType, 2), { version: 2 })
    queryClient.setQueryData(artifactKeys.versions(taskId, targetType), [])
    queryClient.setQueryData(artifactKeys.compare(taskId, targetType, 1, 2), {})
    queryClient.setQueryData(artifactKeys.detail(taskId, 'evidence_map'), {})
    queryClient.setQueryData(artifactKeys.index('other-task'), [])
    queryClient.setQueryData(reportV3Keys.versions(taskId), [])
    queryClient.setQueryData(reportV3Keys.version(taskId, 3), {})
    queryClient.setQueryData(reportV3Keys.quality(taskId), {})
    mockJson({ artifact: { artifact_type: targetType } })
    const { result } = renderHook(() => useRegenerateArtifact(), {
      wrapper: makeWrapper(queryClient),
    })

    await act(async () => {
      await result.current.mutateAsync({
        taskId,
        artifactType: targetType,
        payload: {
          base_version: 3,
          feedback: 'Address the missing benchmark.',
          idempotency_key: 'artifact:decision-memo:request-1',
        },
      })
    })

    expect(queryClient.getQueryState(artifactKeys.index(taskId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(artifactKeys.detail(taskId, targetType))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(artifactKeys.detail(taskId, targetType, 2))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(artifactKeys.versions(taskId, targetType))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(artifactKeys.compare(taskId, targetType, 1, 2))?.isInvalidated).toBe(false)
    expect(queryClient.getQueryState(artifactKeys.detail(taskId, 'evidence_map'))?.isInvalidated).toBe(false)
    expect(queryClient.getQueryState(artifactKeys.index('other-task'))?.isInvalidated).toBe(false)
    expect(queryClient.getQueryState(reportV3Keys.versions(taskId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(reportV3Keys.quality(taskId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(reportV3Keys.version(taskId, 3))?.isInvalidated).toBe(false)
  })
})
