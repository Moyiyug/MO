import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mutate = vi.fn()
vi.mock('@/api/notebooks', () => ({
  useNotebookSettings: () => ({ data: { revision: 3, thinking: 'auto' } }),
  useSettingsWrite: () => ({ phase: 'idle', pending: null }),
  usePatchNotebookSettings: () => ({ mutate }),
}))

import { ThinkingLevelPicker } from './ThinkingLevelPicker'

describe('ThinkingLevelPicker', () => {
  beforeEach(() => { mutate.mockReset(); localStorage.clear() })

  it('patches the conversation setting and remembers the choice', async () => {
    render(<ThinkingLevelPicker conversationId="c1" hasHistory />)
    await userEvent.click(screen.getByRole('button', { name: '思考程度：自动' }))
    expect(screen.getByText(/一次缓存未命中/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('menuitemradio', { name: /^高/ }))
    expect(mutate).toHaveBeenCalledWith({ thinking: 'high', expected_revision: 3 })
    expect(localStorage.getItem('mo.thinking.default')).toBe('high')
  })

  it('applies the remembered level to a new conversation', () => {
    localStorage.setItem('mo.thinking.default', 'low')
    render(<ThinkingLevelPicker conversationId="c2" hasHistory={false} />)
    expect(mutate).toHaveBeenCalledWith({ thinking: 'low', expected_revision: 3 })
  })
})
