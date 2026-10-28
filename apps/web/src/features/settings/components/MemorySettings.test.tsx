import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { MemorySettings } from './MemorySettings'

const item = (id: string, content: string, extra: Record<string, unknown> = {}) => ({
  id, scope: 'user', scope_id: null, kind: 'preference', content, source_ref: 'conversation:c1', status: 'active',
  superseded_by: null, confidence: 1, created_at: '2026-10-29T00:00:00Z', updated_at: '2026-10-29T00:00:00Z', ...extra,
})

function setup() {
  const calls: { url: string; method: string; body?: string }[] = []
  let items = [item('a', '回答先给结论'), item('b', '电脑没有独立显卡', { kind: 'fact', source_ref: 'repro_run:r1' })]
  let settings = { retrieval: true, auto_extract: true }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    calls.push({ url, method, body: init?.body as string | undefined })
    const json = (d: unknown, status = 200) => new Response(JSON.stringify(d), { status, headers: { 'Content-Type': 'application/json' } })
    if (url.includes('/settings/current')) {
      settings = { ...settings, ...JSON.parse(String(init?.body)) }
      return json(settings)
    }
    if (method === 'POST' && url.endsWith('/restore')) {
      items = [...items, item('b', '电脑没有独立显卡')]
      return json(items[items.length - 1])
    }
    if (method === 'POST') {
      const body = JSON.parse(String(init?.body))
      if (body.content.includes('token')) return json({ error: 'SECRET', detail: '看起来包含密钥/密码，不能写入记忆' }, 422)
      items = [item('c', body.content), ...items]
      return json({ op: 'add', item: items[0] })
    }
    if (method === 'DELETE') {
      items = items.filter((i) => !url.endsWith(`/${i.id}`))
      return json({ ok: true })
    }
    if (method === 'PATCH') {
      const body = JSON.parse(String(init?.body))
      items = items.map((i) => (url.endsWith(`/${i.id}`) ? { ...i, content: body.content } : i))
      return json(items.find((i) => url.endsWith(`/${i.id}`)))
    }
    const q = new URL(url, 'http://x').searchParams.get('q')
    return json({ items: q ? items.filter((i) => i.content.includes(q)) : items, settings })
  }))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><MemorySettings /></QueryClientProvider>)
  return calls
}

afterEach(() => vi.unstubAllGlobals())

describe('MemorySettings', () => {
  it('lists memories with kind and source', async () => {
    setup()
    expect(await screen.findByText('回答先给结论')).toBeInTheDocument()
    expect(screen.getByText('对话中自动记住')).toBeInTheDocument()
    expect(screen.getByText('来自复现问答')).toBeInTheDocument()
  })

  it('adds, edits, deletes with undo, and searches', async () => {
    const calls = setup()
    await screen.findByText('回答先给结论')
    fireEvent.change(screen.getByLabelText('添加一条记忆'), { target: { value: '用中文回答' } })
    fireEvent.click(screen.getByRole('button', { name: '记住' }))
    expect(await screen.findByText('已记住。')).toBeInTheDocument()
    expect(await screen.findByText('用中文回答')).toBeInTheDocument()

    fireEvent.click(screen.getAllByRole('button', { name: '编辑' })[1])
    fireEvent.change(screen.getByLabelText('编辑记忆'), { target: { value: '先给结论再解释' } })
    fireEvent.click(screen.getByRole('button', { name: '保存' }))
    expect(await screen.findByText('先给结论再解释')).toBeInTheDocument()

    fireEvent.click(screen.getAllByRole('button', { name: '删除' })[2])
    await waitFor(() => expect(screen.queryByText('电脑没有独立显卡')).not.toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: '撤销' }))
    expect(await screen.findByText('电脑没有独立显卡')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('搜索记忆'), { target: { value: '中文' } })
    await waitFor(() => expect(calls.some((c) => c.url.includes('q=%E4%B8%AD%E6%96%87'))).toBe(true))
  })

  it('shows the secret refusal and toggles settings', async () => {
    const calls = setup()
    await screen.findByText('回答先给结论')
    fireEvent.change(screen.getByLabelText('添加一条记忆'), { target: { value: 'my token abc' } })
    fireEvent.click(screen.getByRole('button', { name: '记住' }))
    expect(await screen.findByText(/不能写入记忆|操作失败/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('switch', { name: '在对话中使用记忆' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT' && c.body === '{"retrieval":false}')).toBe(true))
  })
})
