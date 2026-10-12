import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fetchMetaDefaults } from './meta'

describe('Meta defaults HTTP API', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('reads the server default permissions', async () => {
    const permissions = {
      allow_web_search: false,
      allow_repo_clone: true,
      allow_smoke_test: false,
      allow_dependency_install: false,
      has_gpu: false,
      max_runtime_minutes: 30,
    }
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ permissions }))

    await expect(fetchMetaDefaults()).resolves.toEqual({ permissions })

    expect(fetch).toHaveBeenCalledWith('/api/meta/defaults', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    })
  })
})
