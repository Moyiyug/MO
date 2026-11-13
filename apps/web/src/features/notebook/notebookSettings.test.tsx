import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { notebookKeys } from '@/api/notebooks'
import type { Conversation } from '@/types/agent'
import type { NotebookSettingsResponse } from '@/types/notebook'

import { LensQuickSwitch } from './LensQuickSwitch'
import { NotebookLayout } from './NotebookLayout'
import { NotebookSettingsDialog } from './NotebookSettingsDialog'
import { reconcileSettingsRead } from './settingsWrite'

const SETTINGS = /\/api\/notebooks\/nb-1\/settings$/

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
}

function baseSettings(over: Partial<NotebookSettingsResponse> = {}): NotebookSettingsResponse {
  return {
    goal: '原来的目标',
    level: 'intermediate',
    focus: '',
    chat_mode: 'default',
    response_length: 'default',
    guided: false,
    lens: 'engineering',
    revision: 1,
    ...over,
  }
}

describe('settings reconciliation', () => {
  it('treats an unchanged revision as still unknown', () => {
    const latest = baseSettings()
    expect(reconcileSettingsRead(latest, { lens: 'implementation' }, 1)).toBe('pending')
    expect(reconcileSettingsRead(baseSettings({ lens: 'implementation', revision: 2 }), { lens: 'implementation' }, 1)).toBe('confirmed')
    expect(reconcileSettingsRead(baseSettings({ lens: 'balanced', revision: 4 }), { lens: 'implementation' }, 1)).toBe('conflict')
  })
})

describe('notebook settings dialog', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('keeps a dirty draft and its focus when newer settings arrive, and patches only the dirty field', async () => {
    const user = userEvent.setup()
    let current = baseSettings()
    const calls: { method: string; body?: string }[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      const body = typeof init?.body === 'string' ? init.body : undefined
      if (url.endsWith('/settings')) calls.push({ method, body })
      if (method === 'GET') return json(current)
      const patch = JSON.parse(body ?? '{}') as { goal?: string; expected_revision?: number; lens?: string }
      if (patch.expected_revision !== current.revision) {
        return json({ error: 'SETTINGS_CONFLICT', detail: '设置已在其他页面修改，请载入最新设置后重试。' }, 409)
      }
      current = { ...current, goal: patch.goal ?? current.goal, revision: current.revision + 1 }
      return json(current)
    }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <NotebookSettingsDialog notebookId="nb-1" open onOpenChange={vi.fn()} />
      </QueryClientProvider>,
    )
    const goal = await screen.findByLabelText('我想搞懂什么')
    await user.click(goal)
    await user.type(goal, '再加一句')
    expect(goal).toHaveFocus()
    current = baseSettings({ goal: '别人改的', revision: 5 })
    await client.invalidateQueries({ queryKey: notebookKeys.settings('nb-1') })
    await screen.findByRole('alert')
    expect(goal).toHaveFocus()
    expect(goal).toHaveValue('原来的目标再加一句')
    await user.click(screen.getByRole('button', { name: '保存' }))
    await waitFor(() => expect(calls.some((call) => call.method === 'PATCH')).toBe(true))
    const patch = JSON.parse(calls.find((call) => call.method === 'PATCH')!.body ?? '{}')
    expect(patch).toEqual({ goal: '原来的目标再加一句', expected_revision: 1 })
    expect(patch.lens).toBeUndefined()
  })

  it('does not invent settings when the read fails', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ error: 'request_failed', detail: 'nope' }, 500)))
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <NotebookSettingsDialog notebookId="nb-1" open onOpenChange={vi.fn()} />
      </QueryClientProvider>,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('笔记本设置读取失败，请重试。')
    expect(screen.queryByLabelText('我想搞懂什么')).not.toBeInTheDocument()
  })

  it('keeps edits made during a save and rebases the next explicit save', async () => {
    let respond!: (response: Response) => void
    const requests: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method !== 'PATCH') return json(baseSettings())
      requests.push(JSON.parse(String(init.body)))
      if (requests.length === 1) return new Promise<Response>((resolve) => { respond = resolve })
      return json(baseSettings({ goal: '后改的目标', revision: 3 }))
    }))
    const onOpenChange = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <NotebookSettingsDialog notebookId="nb-1" open onOpenChange={onOpenChange} />
      </QueryClientProvider>,
    )
    const goal = await screen.findByLabelText('我想搞懂什么')
    fireEvent.change(goal, { target: { value: '先提交的目标' } })
    fireEvent.click(screen.getByRole('button', { name: '保存' }))
    await waitFor(() => expect(requests).toEqual([{ goal: '先提交的目标', expected_revision: 1 }]))
    fireEvent.change(goal, { target: { value: '后改的目标' } })
    respond(json(baseSettings({ goal: '先提交的目标', revision: 2 })))
    await waitFor(() => expect(screen.getByRole('button', { name: '保存' })).toBeEnabled())
    expect(onOpenChange).not.toHaveBeenCalled()
    expect(goal).toHaveValue('后改的目标')
    fireEvent.click(screen.getByRole('button', { name: '保存' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(requests[1]).toEqual({ goal: '后改的目标', expected_revision: 2 })
  })

  it('rebases newer edits when a server read confirms an uncertain save', async () => {
    let rejectWrite!: (error: Error) => void
    let current = baseSettings()
    const writes: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method !== 'PATCH') return json(current)
      writes.push(JSON.parse(String(init.body)))
      if (writes.length === 1) return new Promise<Response>((_resolve, reject) => { rejectWrite = reject })
      current = baseSettings({ goal: '更新的本地目标', revision: 3 })
      return json(current)
    }))
    render(
      <QueryClientProvider client={new QueryClient()}>
        <NotebookSettingsDialog notebookId="nb-1" open onOpenChange={vi.fn()} />
      </QueryClientProvider>,
    )
    const goal = await screen.findByLabelText('我想搞懂什么')
    fireEvent.change(goal, { target: { value: '第一次保存' } })
    fireEvent.click(screen.getByRole('button', { name: '保存' }))
    await waitFor(() => expect(writes).toHaveLength(1))
    fireEvent.change(goal, { target: { value: '更新的本地目标' } })
    current = baseSettings({ goal: '第一次保存', revision: 2 })
    rejectWrite(new TypeError('connection lost after server received the request'))
    await waitFor(() => expect(screen.getByRole('button', { name: '保存' })).toBeEnabled())
    expect(goal).toHaveValue('更新的本地目标')
    fireEvent.click(screen.getByRole('button', { name: '保存' }))
    await waitFor(() => expect(writes[1]).toEqual({ goal: '更新的本地目标', expected_revision: 2 }))
  })
})

describe('lens quick switch', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('patches the future lens and ignores a broadcast payload', async () => {
    const user = userEvent.setup()
    let current = baseSettings()
    const calls: { method: string }[] = []
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      calls.push({ method })
      if (method === 'GET') return json(current)
      const patch = JSON.parse(String(init?.body)) as { lens: NotebookSettingsResponse['lens']; expected_revision: number }
      expect(patch).toEqual({ lens: 'implementation', expected_revision: 1 })
      current = { ...current, lens: patch.lens, revision: 2 }
      return json(current)
    }))
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
        <LensQuickSwitch notebookId="nb-1" />
      </QueryClientProvider>,
    )
    const trigger = await screen.findByRole('button', { name: '关注：工程思路 ▾' })
    await user.click(trigger)
    const dialog = await screen.findByRole('dialog', { name: '选择关注视角' })
    expect(dialog.closest('.m3-lens-pop-layer')?.parentElement).toBe(document.body)
    await user.click(screen.getByRole('radio', { name: '实现细节' }))
    expect(await screen.findByRole('status')).toHaveTextContent('已切换，下一轮生效')
    expect(screen.getByRole('button', { name: '关注：实现细节 ▾' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('radio', { name: '实现细节' })).toHaveFocus())
    const gets = calls.filter((call) => call.method === 'GET').length
    const channel = new BroadcastChannel('mo-notebook-settings:nb-1')
    channel.postMessage({ lens: 'balanced' })
    channel.close()
    await waitFor(() => expect(calls.filter((call) => call.method === 'GET').length).toBeGreaterThan(gets))
    expect(screen.getByRole('button', { name: '关注：实现细节 ▾' })).toBeInTheDocument()
  })

  it('moves with the keyboard and restores focus after the save', async () => {
    const user = userEvent.setup()
    let current = baseSettings()
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      if (method === 'GET') return json(current)
      const patch = JSON.parse(String(init?.body)) as { lens: NotebookSettingsResponse['lens'] }
      current = { ...current, lens: patch.lens, revision: current.revision + 1 }
      return json(current)
    }))
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
        <LensQuickSwitch notebookId="nb-1" />
      </QueryClientProvider>,
    )
    await user.click(await screen.findByRole('button', { name: '关注：工程思路 ▾' }))
    const engineering = await screen.findByRole('radio', { name: '工程思路' })
    engineering.focus()
    await user.keyboard('{ArrowRight}')
    await waitFor(() => expect(screen.getByRole('radio', { name: '均衡' })).toHaveFocus())
    await user.keyboard('{End}')
    await waitFor(() => expect(screen.getByRole('radio', { name: '实现细节' })).toHaveFocus())
    await user.keyboard('{Home}')
    await waitFor(() => expect(screen.getByRole('radio', { name: '工程思路' })).toHaveFocus())
    await user.keyboard('{Escape}')
    expect(screen.getByRole('button', { name: '关注：工程思路 ▾' })).toHaveFocus()
    expect(screen.queryByRole('dialog', { name: '选择关注视角' })).not.toBeInTheDocument()
  })

  it('keeps the saved label when the save times out on the old revision', async () => {
    const realTimeout = globalThis.setTimeout
    vi.spyOn(globalThis, 'setTimeout').mockImplementation(((fn: TimerHandler, delay?: number, ...args: unknown[]) => {
      const wait = typeof delay === 'number' && delay >= 10_000 ? 0 : delay
      return realTimeout(fn, wait, ...args)
    }) as typeof setTimeout)
    const current = baseSettings()
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      if (method === 'GET') return json(current)
      return await new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
      })
    }))
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
        <LensQuickSwitch notebookId="nb-1" />
      </QueryClientProvider>,
    )
    fireEvent.click(await screen.findByRole('button', { name: '关注：工程思路 ▾' }))
    fireEvent.click(await screen.findByRole('radio', { name: '实现细节' }))
    expect(await screen.findByText('保存结果待确认')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '关注：工程思路 ▾' })).toBeDisabled()
    expect(screen.queryByRole('dialog', { name: '选择关注视角' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重新确认' })).toBeInTheDocument()
  })

  it('keeps the unknown state until a reread shows the late commit', async () => {
    const realTimeout = globalThis.setTimeout
    vi.spyOn(globalThis, 'setTimeout').mockImplementation(((fn: TimerHandler, delay?: number, ...args: unknown[]) => {
      const wait = typeof delay === 'number' && delay >= 10_000 ? 0 : delay
      return realTimeout(fn, wait, ...args)
    }) as typeof setTimeout)
    let current = baseSettings()
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      if (method === 'GET') return json(current)
      return await new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
      })
    }))
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
        <LensQuickSwitch notebookId="nb-1" />
      </QueryClientProvider>,
    )
    fireEvent.click(await screen.findByRole('button', { name: '关注：工程思路 ▾' }))
    fireEvent.click(await screen.findByRole('radio', { name: '实现细节' }))
    fireEvent.click(await screen.findByRole('button', { name: '重新确认' }))
    expect(await screen.findByText('保存结果待确认')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '关注：工程思路 ▾' })).toBeDisabled()
    current = { ...current, lens: 'implementation', revision: 2 }
    fireEvent.click(screen.getByRole('button', { name: '重新确认' }))
    expect(await screen.findByText('已切换，下一轮生效')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '关注：实现细节 ▾' })).toBeEnabled()
  })

  it('opens again after a rejected save', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(baseSettings())))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    client.setQueryData(notebookKeys.settingsWrite('nb-1'), {
      phase: 'error', pending: { lens: 'balanced' }, message: '没有保存。已保存的设置未改变。', baseRevision: 1,
    })
    render(
      <QueryClientProvider client={client}>
        <LensQuickSwitch notebookId="nb-1" />
      </QueryClientProvider>,
    )
    await userEvent.click(await screen.findByRole('button', { name: '关注：工程思路 ▾' }))
    expect(await screen.findByRole('dialog', { name: '选择关注视角' })).toBeInTheDocument()
  })

  it('is read-only for an archived notebook', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(baseSettings({ lens: 'balanced' }))))
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <LensQuickSwitch notebookId="nb-1" archived />
      </QueryClientProvider>,
    )
    expect(await screen.findByRole('button', { name: '关注：均衡 ▾' })).toBeDisabled()
  })
})

describe('notebook run guard', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('shows the frozen turn lens and blocks a new question while a save is unknown', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (SETTINGS.test(url)) return json(baseSettings())
      if (url.includes('/guide')) {
        return json({ title: '指南', summary: '', source_count: 0, enabled_count: 0, read_first: [], questions: ['为什么用这个结构？'], has_repo: false })
      }
      return json([])
    }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    client.setQueryData(notebookKeys.settingsWrite('nb-1'), {
      phase: 'unknown', pending: { lens: 'implementation' }, message: '保存结果待确认', baseRevision: 1,
    })
    const conversation = {
      id: 'nb-1', title: '学习', status: 'idle', last_message_seq: 1, last_event_seq: 1,
      active_turn_id: 'turn-1', created_at: '', updated_at: '', archived_at: null,
      active_turn_preference_snapshot: { schema_version: 1, lens: 'balanced' },
    } as Conversation
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <NotebookLayout
            conversationId="nb-1"
            conversation={conversation}
            messages={[{
              id: 'm1', conversation_id: 'nb-1', seq: 1, role: 'user', content: '旧问题', turn_id: 'turn-1',
              tool_call_id: null, task_id: null, evidence_ids: [], idempotency_key: null, input_fingerprint: null,
              created_at: '', preference_snapshot: null,
            }]}
            streamConnection="idle"
            archived={false}
            activeTurn={false}
            evidenceTaskIds={{}}
            onEvidence={vi.fn()}
            composer={(extra) => <button type="button" disabled={extra.sendBlocked}>探针发送</button>}
            timeline={() => <div>时间线</div>}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(await screen.findByRole('button', { name: '关注：工程思路 ▾' })).toBeDisabled()
    expect(screen.getByText('本次使用：均衡')).toBeInTheDocument()
    expect(screen.getByText('设置还在保存或结果待确认，先不开始新的一轮。')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '探针发送' })).toBeDisabled()
    expect(await screen.findByRole('button', { name: /为什么用这个结构/ })).toBeDisabled()
  })
})
