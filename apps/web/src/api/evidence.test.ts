import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fetchEvidence } from './evidence'

describe('Evidence HTTP API', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('encodes the task ID when reading the canonical evidence resource', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(Response.json([]))

    await expect(fetchEvidence('task /?#')).resolves.toEqual([])

    expect(fetch).toHaveBeenCalledWith('/api/tasks/task%20%2F%3F%23/evidence', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    })
  })
})
