import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { LearningPreferences } from '@/types/learningPreferences'
import { learningPreferenceKeys } from '@/api/learningPreferences'

import { LearningPreferences as LearningPreferencesView } from './LearningPreferences'

const PREF = '/api/settings/learning-preferences'

type Call = { url: string; method: string; body?: string }

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
}

function mockServer(initial: LearningPreferences = { lens: 'engineering', level: 'intermediate', response_length: 'default', chat_mode: 'default', revision: 0 }) {
  let current = { ...initial }
  const calls: Call[] = []
  let failGet = false
  let patchStatus = 0
  let hangPatch = false
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = typeof init?.body === 'string' ? init.body : undefined
    calls.push({ url, method, body })
    if (!url.endsWith(PREF)) return json({ error: 'unexpected', detail: url }, 500)
    if (method === 'GET') {
      if (failGet) return json({ error: 'request_failed', detail: '暂时读不到' }, 500)
      return json(current)
    }
    if (method === 'PATCH') {
      if (hangPatch) {
        return await new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
        })
      }
      if (patchStatus === 409) {
        current = { ...current, lens: 'balanced', revision: current.revision + 2 }
        return json({ error: 'SETTINGS_CONFLICT', detail: '设置已在其他页面修改，请载入最新设置后重试。' }, 409)
      }
      if (patchStatus === 422) return json({ error: 'request_failed', detail: '关注视角不在可选范围内。' }, 422)
      const payload = JSON.parse(body ?? '{}') as { lens: LearningPreferences['lens']; expected_revision: number }
      if (payload.expected_revision !== current.revision) {
        return json({ error: 'SETTINGS_CONFLICT', detail: '设置已在其他页面修改，请载入最新设置后重试。' }, 409)
      }
      if (payload.lens !== current.lens) current = { ...current, lens: payload.lens, revision: current.revision + 1 }
      return json(current)
    }
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return {
    calls,
    read: () => current,
    setFailGet: (value: boolean) => { failGet = value },
    setPatchStatus: (value: number) => { patchStatus = value },
    setHangPatch: (value: boolean) => { hangPatch = value },
    setCurrent: (value: LearningPreferences) => { current = value },
  }
}

function renderView(client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })) {
  return render(
    <QueryClientProvider client={client}>
      <LearningPreferencesView />
    </QueryClientProvider>,
  )
}

describe('LearningPreferences', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('shows the server value only after a successful read', async () => {
    let release: (response: Response) => void = () => {}
    const pending = new Promise<Response>((resolve) => { release = resolve })
    vi.stubGlobal('fetch', vi.fn(() => pending))
    renderView()
    expect(screen.getByRole('status')).toHaveTextContent('正在读取学习偏好')
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    release(json({ lens: 'engineering', level: 'intermediate', response_length: 'default', chat_mode: 'default', revision: 0 }))
    expect(await screen.findByRole('radio', { name: '工程思路' })).toBeChecked()
    expect(screen.getByText('关注视角')).toBeInTheDocument()
    expect(screen.getByText('回答偏重设计思路还是实现细节，已有笔记本可单独调整')).toBeInTheDocument()
    expect(document.querySelector('.m3-settings-card')).not.toHaveAttribute('aria-disabled')
    expect(screen.getByRole('combobox', { name: '我的水平' })).toHaveValue('intermediate')
    expect(screen.getByRole('switch', { name: '默认开启导师模式' })).toHaveAttribute('aria-checked', 'false')
    const lengths = screen.getByRole('group', { name: '回复长度' })
    expect(lengths.querySelector('[aria-pressed="true"]')).toHaveTextContent('默认')
  })

  it('saves level, response length and tutor mode with the current revision', async () => {
    const calls: { body: Record<string, unknown> }[] = []
    let state = { lens: 'engineering', level: 'intermediate', response_length: 'default', chat_mode: 'default', revision: 0 }
    vi.stubGlobal('fetch', vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body))
        calls.push({ body })
        const rest = { ...body }
        delete rest.expected_revision
        state = { ...state, ...rest, revision: state.revision + 1 }
      }
      return json(state)
    }))
    renderView()
    await screen.findByRole('radio', { name: '工程思路' })
    const level = screen.getByRole('combobox', { name: '我的水平' })
    await waitFor(() => expect(level).not.toBeDisabled())
    fireEvent.change(level, { target: { value: 'expert' } })
    await waitFor(() => expect(calls[0]?.body).toEqual({ level: 'expert', expected_revision: 0 }))
    await waitFor(() => expect(screen.getByRole('combobox', { name: '我的水平' })).toHaveValue('expert'))
    fireEvent.click(screen.getByRole('switch', { name: '默认开启导师模式' }))
    await waitFor(() => expect(calls[1]?.body).toEqual({ chat_mode: 'tutor', expected_revision: 1 }))
  })

  it('does not invent a saved lens when the read fails', async () => {
    const server = mockServer()
    server.setFailGet(true)
    renderView()
    expect(await screen.findByRole('alert')).toHaveTextContent('学习偏好读取失败，请重试。')
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    server.setFailGet(false)
    fireEvent.click(screen.getByRole('button', { name: '重试' }))
    expect(await screen.findByRole('radio', { name: '工程思路' })).toBeChecked()
  })

  it('keeps a failed save draft visible and retries only the read after a cache refresh fails', async () => {
    const server = mockServer()
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    renderView(client)
    await screen.findByRole('radio', { name: '工程思路' })
    server.setPatchStatus(422)
    fireEvent.click(screen.getByRole('radio', { name: '实现细节' }))
    await screen.findByRole('alert')

    server.setFailGet(true)
    await act(() => client.invalidateQueries({ queryKey: learningPreferenceKeys.global() }))
    expect(await screen.findByRole('status')).toHaveTextContent('状态暂未同步')
    expect(screen.getByRole('radio', { name: '实现细节' })).toBeChecked()
    expect(screen.getByText(/已保存的默认偏好仍是工程思路/)).toBeInTheDocument()

    server.setFailGet(false)
    fireEvent.click(screen.getByRole('button', { name: '重试读取' }))
    await waitFor(() => expect(screen.queryByText('状态暂未同步')).not.toBeInTheDocument())
    expect(screen.getByRole('radio', { name: '实现细节' })).toBeChecked()
    expect(server.calls.filter((call) => call.method === 'PATCH')).toHaveLength(1)
  })

  it('patches the changed lens and leaves existing notebooks untouched', async () => {
    const server = mockServer()
    renderView()
    fireEvent.click(await screen.findByRole('radio', { name: '实现细节' }))
    expect(await screen.findByRole('status')).toHaveTextContent('已保存。之后新建的笔记本使用这一偏好。')
    expect(screen.getByRole('radio', { name: '实现细节' })).toBeChecked()
    const patches = server.calls.filter((call) => call.method === 'PATCH')
    expect(patches).toHaveLength(1)
    expect(JSON.parse(patches[0].body ?? '{}')).toEqual({ lens: 'implementation', expected_revision: 0 })
    expect(server.read()).toMatchObject({ lens: 'implementation', revision: 1 })
    expect(server.calls.every((call) => call.url.endsWith(PREF))).toBe(true)
    fireEvent.click(screen.getByRole('radio', { name: '实现细节' }))
    await waitFor(() => expect(server.calls.filter((call) => call.method === 'PATCH')).toHaveLength(1))
  })

  it('keeps the pending choice on a conflict until the user loads the latest settings', async () => {
    const server = mockServer()
    renderView()
    await screen.findByRole('radio', { name: '工程思路' })
    server.setPatchStatus(409)
    fireEvent.click(screen.getByRole('radio', { name: '实现细节' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('设置已在其他页面修改，请载入最新设置后重试。')
    expect(screen.getByRole('radio', { name: '实现细节' })).toBeChecked()
    expect(screen.getByText(/已保存的默认偏好仍是工程思路/)).toBeInTheDocument()
    expect(server.calls.filter((call) => call.method === 'GET')).toHaveLength(1)
    fireEvent.click(screen.getByRole('radio', { name: '均衡' }))
    expect(server.calls.filter((call) => call.method === 'PATCH')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: '载入最新设置' }))
    expect(await screen.findByRole('radio', { name: '均衡' })).toBeChecked()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    server.setPatchStatus(0)
    fireEvent.click(screen.getByRole('radio', { name: '实现细节' }))
    await waitFor(() => expect(server.calls.filter((call) => call.method === 'PATCH')).toHaveLength(2))
    expect(JSON.parse(server.calls.filter((call) => call.method === 'PATCH')[1].body ?? '{}')).toEqual({
      lens: 'implementation',
      expected_revision: 2,
    })
  })

  it('keeps the saved value and the pending choice when the save is rejected', async () => {
    const server = mockServer()
    renderView()
    await screen.findByRole('radio', { name: '工程思路' })
    server.setPatchStatus(422)
    fireEvent.click(screen.getByRole('radio', { name: '实现细节' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('关注视角不在可选范围内。')
    expect(screen.getByText(/已保存的默认偏好仍是工程思路/)).toBeInTheDocument()
    expect(screen.getByText(/待应用：实现细节/)).toBeInTheDocument()
    expect(server.read()).toMatchObject({ lens: 'engineering', revision: 0 })
    server.setPatchStatus(0)
    fireEvent.click(screen.getByRole('button', { name: '重试保存' }))
    expect(await screen.findByRole('status')).toHaveTextContent('已保存。之后新建的笔记本使用这一偏好。')
    expect(server.read().lens).toBe('implementation')
  })

  it('reconciles a timeout by reading instead of sending the patch again', async () => {
    const realTimeout = globalThis.setTimeout
    vi.spyOn(globalThis, 'setTimeout').mockImplementation(((fn: TimerHandler, delay?: number, ...args: unknown[]) => {
      const wait = typeof delay === 'number' && delay >= 10_000 ? 0 : delay
      return realTimeout(fn, wait, ...args)
    }) as typeof setTimeout)
    const server = mockServer()
    server.setHangPatch(true)
    renderView()
    expect(await screen.findByRole('radio', { name: '工程思路' })).toBeChecked()
    fireEvent.click(screen.getByRole('radio', { name: '实现细节' }))
    expect(await screen.findByText('保存结果待确认')).toBeInTheDocument()
    expect(server.calls.filter((call) => call.method === 'PATCH')).toHaveLength(1)
    server.setHangPatch(false)
    server.setCurrent({ lens: 'implementation', level: 'intermediate', response_length: 'default', chat_mode: 'default', revision: 1 })
    fireEvent.click(screen.getByRole('button', { name: '重新确认' }))
    expect(await screen.findByRole('status')).toHaveTextContent('已保存。之后新建的笔记本使用这一偏好。')
    expect(server.calls.filter((call) => call.method === 'PATCH')).toHaveLength(1)
    expect(screen.getByRole('radio', { name: '实现细节' })).toBeChecked()
  })
})
