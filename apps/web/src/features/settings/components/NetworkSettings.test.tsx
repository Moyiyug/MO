import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { NetworkSettings } from './NetworkSettings'

const settings = {
  mode: 'auto', proxy_url: '', trust_fake_ip: null, updated_at: null, saved: false,
  effective_proxy: null, env_proxy: null, effective_trust_fake_ip: false, env_trust_fake_ip: false,
  fake_ip_ranges: '', learned_fake_ip_ranges: '10.10.0.0/16',
}
const report = {
  checked_at: '2026-10-23T07:00:00Z', proxy_in_use: '直连', fake_ip_detected: true, env_proxy: null,
  dns: [], local_proxies: [{ port: 7897, kinds: ['http', 'socks5'], url: 'http://127.0.0.1:7897', label: '混合端口（HTTP + SOCKS5，Clash mixed-port）' }],
  targets: [
    { id: 'github_api', label: 'GitHub API', purpose: '搜索仓库', status: 'ok', latency_ms: 210, detail: 'HTTP 200', fake_ip: true, guard_blocked: true },
    { id: 'arxiv', label: 'arXiv', purpose: '论文', status: 'timeout', latency_ms: null, detail: '', fake_ip: false },
  ],
  recommendation: { mode: 'auto', proxy_url: '', trust_fake_ip: true, reason: '检测到 TUN / fake-ip。' },
}

function setup() {
  const calls: { url: string; method: string; body?: string }[] = []
  let current: Record<string, unknown> = { ...settings }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    calls.push({ url, method, body: init?.body as string | undefined })
    const json = (d: unknown, status = 200) => new Response(JSON.stringify(d), { status, headers: { 'Content-Type': 'application/json' } })
    if (url.endsWith('/detect')) return json(report)
    if (url.endsWith('/apply-recommended')) {
      current = { ...current, trust_fake_ip: true, effective_trust_fake_ip: true, saved: true }
      return json({ settings: current, recommendation: report.recommendation, report })
    }
    if (method === 'PUT') {
      const body = JSON.parse(String(init?.body))
      if (body.mode === 'custom' && !body.proxy_url.includes('://') && !/:\d+$/.test(body.proxy_url)) return json({ detail: '代理地址需要包含主机和端口' }, 422)
      current = { ...current, ...body, effective_proxy: body.mode === 'custom' ? body.proxy_url : null, effective_trust_fake_ip: body.trust_fake_ip ?? current.effective_trust_fake_ip } as Record<string, unknown>
      return json(current)
    }
    return json(current)
  }))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><NetworkSettings /></QueryClientProvider>)
  return calls
}

afterEach(() => vi.unstubAllGlobals())

describe('NetworkSettings', () => {
  it('detects and shows per-target status with fake-ip warning', async () => {
    setup()
    fireEvent.click(await screen.findByRole('button', { name: /检测网络/ }))
    expect(await screen.findByText(/检测到 TUN \/ fake-ip：github.com/)).toBeInTheDocument()
    expect(screen.getByText('fake-ip 被拦')).toBeInTheDocument()
    expect(screen.getByText('超时')).toBeInTheDocument()
    expect(screen.getByText(/7897（混合端口/)).toBeInTheDocument()
  })

  it('applies only the recommendation shown after detection', async () => {
    const calls = setup()
    fireEvent.click(await screen.findByRole('button', { name: '检测网络' }))
    fireEvent.click(await screen.findByRole('button', { name: '应用本次建议' }))
    expect(await screen.findByText(/已应用本次建议/)).toBeInTheDocument()
    expect(calls.some((c) => c.url.endsWith('/apply-recommended'))).toBe(false)
    expect(JSON.parse(calls.find((c) => c.method === 'PUT')?.body ?? '{}')).toMatchObject({ mode: 'auto', trust_fake_ip: true, fake_ip_ranges: settings.fake_ip_ranges })
    await waitFor(() => expect(screen.getByRole('switch', { name: '信任 fake-ip' })).toHaveAttribute('aria-checked', 'true'))
  })

  it('saves a custom proxy and a mode change immediately', async () => {
    const calls = setup()
    fireEvent.click(await screen.findByRole('radio', { name: '直连' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT' && c.body?.includes('"direct"'))).toBe(true))
    fireEvent.click(screen.getByRole('radio', { name: '自定义代理' }))
    fireEvent.change(screen.getByLabelText('代理地址'), { target: { value: 'http://127.0.0.1:7890' } })
    fireEvent.click(screen.getByRole('button', { name: '保存' }))
    expect(await screen.findByText('已保存代理地址，立即生效。')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PUT' && c.body?.includes('http://127.0.0.1:7890'))).toBe(true)
  })

  it('saves custom fake-ip ranges and shows learned ones', async () => {
    const calls = setup()
    expect(await screen.findByText('检测已自动识别：10.10.0.0/16')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('自定义 fake-ip 网段（可选）'), { target: { value: '28.0.0.0/8' } })
    fireEvent.click(screen.getByRole('button', { name: '保存网段' }))
    expect(await screen.findByText('已保存自定义 fake-ip 网段，立即生效。')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PUT' && c.body?.includes('"fake_ip_ranges":"28.0.0.0/8"'))).toBe(true)
  })
})
