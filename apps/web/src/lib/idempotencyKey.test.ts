import { afterEach, describe, expect, it, vi } from 'vitest'

import { createIdempotencyKey } from './idempotencyKey'

describe('createIdempotencyKey', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('prefixes a caller scope to a fresh UUID without persisting it', () => {
    const randomUUID = vi
      .spyOn(crypto, 'randomUUID')
      .mockReturnValueOnce('11111111-1111-4111-8111-111111111111')
      .mockReturnValueOnce('22222222-2222-4222-8222-222222222222')

    expect(createIdempotencyKey('message:conversation-1')).toBe(
      'message:conversation-1:11111111-1111-4111-8111-111111111111',
    )
    expect(createIdempotencyKey('message:conversation-1')).toBe(
      'message:conversation-1:22222222-2222-4222-8222-222222222222',
    )
    expect(randomUUID).toHaveBeenCalledTimes(2)
  })
})
