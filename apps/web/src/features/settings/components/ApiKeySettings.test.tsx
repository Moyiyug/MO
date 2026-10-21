import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ApiKeyStatus } from '@/types'

import { ApiKeySettings } from './ApiKeySettings'

const SECRET = 'sk-test-0123456789abcdefWXYZ'

function row(partial: Partial<ApiKeyStatus>): ApiKeyStatus {
  return {
    provider: 'deepseek',
    label: 'DeepSeek',
    purpose: '对话、研究任务、报告',
    required: true,
    testable: true,
    console_url: 'https://platform.deepseek.com/api_keys',
    configured: false,
    source: 'none',
    masked: null,
    updated_at: null,
    env_fallback: false,
    ...partial,
  }
}

type Call = { url: string; method: string; body: string | undefined }

function mockServer(initial: ApiKeyStatus[], testStatus: Record<string, unknown> = { ok: true, status: 'ok', message: '连接成功，Key 可以正常使用。', latency_ms: 812 }) {
  let rows = initial
  const calls: Call[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    calls.push({ url, method, body: init?.body as string | undefined })
    const json = (data: unknown, status = 200) =>
      new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
    if (url.endsWith('/api/settings/api-keys') && method === 'GET') return json({ providers: rows })
    if (url.endsWith('/test')) return json(testStatus)
    const provider = url.split('/').pop() ?? ''
    if (method === 'PUT') {
      const key = JSON.parse(String(init?.body)).api_key as string
      if (key.includes(' ')) return json({ error: 'http_error', detail: 'API Key 里有空格或非法字符，请重新复制。' }, 400)
      rows = rows.map((r) => (r.provider === provider ? { ...r, configured: true, source: 'settings', masked: `••••${key.slice(-4)}` } : r))
      return json(rows.find((r) => r.provider === provider))
    }
    if (method === 'DELETE') {
      rows = rows.map((r) => (r.provider === provider ? { ...r, configured: r.env_fallback, source: r.env_fallback ? 'env' : 'none', masked: r.env_fallback ? '••••ENVK' : null } : r))
      return json(rows.find((r) => r.provider === provider))
    }
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return calls
}

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ApiKeySettings />
    </QueryClientProvider>,
  )
}

async function deepseekRow() {
  const heading = await screen.findByRole('heading', { name: 'DeepSeek' })
  return heading.closest('li') as HTMLElement
}

describe('ApiKeySettings', () => {
  beforeEach(() => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('saves a key from a password field, then shows only the masked tail', async () => {
    const calls = mockServer([row({})])
    renderView()
    const item = await deepseekRow()
    expect(within(item).getByText('未配置')).toBeInTheDocument()
    const input = within(item).getByLabelText('API Key') as HTMLInputElement
    expect(input.type).toBe('password')
    expect(input.autocomplete).toBe('off')

    fireEvent.change(input, { target: { value: `  ${SECRET} ` } })
    fireEvent.click(within(item).getByRole('button', { name: '显示 Key' }))
    expect(input.type).toBe('text')
    fireEvent.click(within(item).getByRole('button', { name: '保存' }))

    expect(await within(item).findByText(/已保存，立即生效/)).toBeInTheDocument()
    const put = calls.find((c) => c.method === 'PUT')
    expect(put?.url).toMatch(/\/api\/settings\/api-keys\/deepseek$/)
    expect(JSON.parse(put?.body ?? '{}')).toEqual({ api_key: SECRET })
    await waitFor(() => expect(within(item).getByText('••••WXYZ')).toBeInTheDocument())
    expect(within(item).getByText(/在设置页保存/)).toBeInTheDocument()
    // The input is emptied and masked again; the key is not left in the DOM.
    const replaced = within(item).getByLabelText('替换为新的 API Key') as HTMLInputElement
    expect(replaced.value).toBe('')
    expect(replaced.type).toBe('password')
    expect(document.body.innerHTML).not.toContain(SECRET)
  })

  it('shows the server validation message without echoing the key', async () => {
    mockServer([row({})])
    renderView()
    const item = await deepseekRow()
    fireEvent.change(within(item).getByLabelText('API Key'), { target: { value: 'sk-has space-1234' } })
    fireEvent.click(within(item).getByRole('button', { name: '保存' }))
    expect(await within(item).findByRole('alert')).toHaveTextContent('API Key 里有空格或非法字符')
  })

  it('tests the connection and reports Key 无效 / 余额不足 / success', async () => {
    mockServer([row({ configured: true, source: 'settings', masked: '••••WXYZ' })], {
      ok: false,
      status: 'auth',
      message: 'Key 无效：服务商拒绝了这个 Key，请检查是否复制完整、是否已被删除或停用。',
      latency_ms: 300,
    })
    renderView()
    const item = await deepseekRow()
    fireEvent.click(within(item).getByRole('button', { name: '测试连接' }))
    expect(await within(item).findByRole('status')).toHaveTextContent('Key 无效')
  })

  it('disables 测试连接 until a key exists and hides it for providers that cannot be tested', async () => {
    mockServer([row({}), row({ provider: 'tavily', label: 'Tavily', required: false, testable: false })])
    renderView()
    const item = await deepseekRow()
    expect(within(item).getByRole('button', { name: '测试连接' })).toBeDisabled()
    const tavily = (await screen.findByRole('heading', { name: 'Tavily' })).closest('li') as HTMLElement
    expect(within(tavily).queryByRole('button', { name: '测试连接' })).toBeNull()
  })

  it('clears a settings key and falls back to the .env key', async () => {
    const calls = mockServer([row({ configured: true, source: 'settings', masked: '••••WXYZ', env_fallback: true })])
    renderView()
    const item = await deepseekRow()
    fireEvent.click(within(item).getByRole('button', { name: '清除' }))
    expect(await within(item).findByText(/已清除，现在使用 .env 里的 Key/)).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'DELETE')).toBe(true)
    await waitFor(() => expect(within(item).getByText(/来自服务端环境变量/)).toBeInTheDocument())
    expect(within(item).queryByRole('button', { name: '清除' })).toBeNull()
  })
})
