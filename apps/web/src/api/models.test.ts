import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fetchModelCapabilities } from './models'

describe('Model capabilities HTTP API', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('reads only the existing safe capabilities endpoint', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ profiles: [], default_routes: {} }))

    await expect(fetchModelCapabilities()).resolves.toEqual({ profiles: [], default_routes: {} })

    expect(fetch).toHaveBeenCalledWith('/api/models/capabilities', {
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    })
  })
})
