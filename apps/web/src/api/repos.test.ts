import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fetchRepoCards } from './repos'

describe('RepoCard HTTP API', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('reads the existing task RepoCard resource with an encoded task ID', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(Response.json([]))

    await expect(fetchRepoCards('task /?#')).resolves.toEqual([])

    expect(fetch).toHaveBeenCalledWith('/api/tasks/task%20%2F%3F%23/repos', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    })
  })
})
