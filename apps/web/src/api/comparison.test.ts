import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fetchComparison, recomputeComparison } from './comparison'

describe('Comparison HTTP API', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('encodes task IDs for reads and weight recomputation', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ id: 'comparison-1' }))
    await fetchComparison('task /?#')
    expect(fetch).toHaveBeenLastCalledWith('/api/tasks/task%20%2F%3F%23/comparison', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    })

    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ id: 'comparison-1' }))
    await recomputeComparison('task /?#', { weights: { quality: 1 } })
    expect(fetch).toHaveBeenLastCalledWith('/api/tasks/task%20%2F%3F%23/comparison', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
      method: 'POST',
      body: JSON.stringify({ weights: { quality: 1 } }),
    })
  })
})
