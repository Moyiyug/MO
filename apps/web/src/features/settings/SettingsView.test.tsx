import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useModelCapabilities } from '@/api/models'
import { renderWithProviders } from '@/test/renderWithProviders'

import { SettingsView } from './SettingsView'

vi.mock('@/api/apiKeys', () => ({
  useApiKeys: () => ({ data: { providers: [] }, isLoading: false, isError: false, error: null, refetch: vi.fn() }),
  useSaveApiKey: () => ({ mutate: vi.fn(), isPending: false }),
  useClearApiKey: () => ({ mutate: vi.fn(), isPending: false }),
  useTestApiKey: () => ({ mutate: vi.fn(), isPending: false }),
}))

vi.mock('@/api/models', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/models')>()
  return { ...actual, useModelCapabilities: vi.fn() }
})

const responseWithUnexpectedSecrets = {
  profiles: [
    {
      id: 'reasoning-primary',
      provider: 'openai-compatible',
      model_name: 'Reasoning profile',
      capabilities: { text: true, reasoning: true, vision: false, video: false, tool_calling: true, json_mode: true, long_context: true },
      has_api_key: true,
      default_temperature: 0.2,
      api_key: 'sk-secret-value',
      api_key_env: 'OPENAI_API_KEY',
      base_url: 'https://secret.example.test/v1',
      token: 'token-value',
    },
    {
      id: 'vision-optional',
      provider: 'vision-provider',
      model_name: 'Vision profile',
      capabilities: { text: true, reasoning: false, vision: true, video: false, tool_calling: false, json_mode: false, long_context: false },
      has_api_key: false,
      default_temperature: null,
    },
  ],
  default_routes: { default: 'reasoning-primary', vision: 'vision-optional' },
}

function renderSection(section: string) {
  return render(
    <MemoryRouter initialEntries={[`/settings/${section}`]}>
      <SettingsView section={section} />
    </MemoryRouter>,
  )
}

describe('SettingsView', () => {
  beforeEach(() => {
    vi.mocked(useModelCapabilities).mockReturnValue({
      data: responseWithUnexpectedSecrets,
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never)
  })

  it('shows one section at a time and routes the sidebar to that section', () => {
    renderSection('models')

    expect(screen.getByRole('heading', { name: 'Reasoning profile' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Vision profile' })).toBeInTheDocument()
    expect(screen.getByText('推理')).toBeInTheDocument()
    expect(screen.getByText('工具调用')).toBeInTheDocument()
    expect(screen.getByText('视觉')).toBeInTheDocument()
    expect(screen.getByText('已配置')).toBeInTheDocument()
    expect(screen.getByText('待配置')).toBeInTheDocument()
    expect(screen.getByText(/在「API 密钥」里填写对应服务商/)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'API 密钥' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: '学习偏好' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: '模型分工' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: '学习偏好' })).toHaveAttribute('href', '/settings/learning')
    expect(screen.getByRole('link', { name: /^模型$/ })).toHaveAttribute('href', '/settings/models')
    expect(screen.getByRole('link', { name: /^模型$/ })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: '关于 MO' })).toHaveAttribute('href', '/settings/about')
  })

  it('never renders secret-like response extras, environment names, base URLs, or token values', () => {
    renderSection('models')

    expect(screen.queryByText(/sk-secret-value/)).not.toBeInTheDocument()
    expect(screen.queryByText(/OPENAI_API_KEY/)).not.toBeInTheDocument()
    expect(screen.queryByText(/secret\.example\.test/)).not.toBeInTheDocument()
    expect(screen.queryByText(/token-value/)).not.toBeInTheDocument()
  })

  it('keeps model information visible after a refresh fails and offers a read retry', () => {
    const refetch = vi.fn()
    vi.mocked(useModelCapabilities).mockReturnValue({
      data: responseWithUnexpectedSecrets,
      isLoading: false,
      isError: true,
      error: new Error('Private provider details'),
      refetch,
    } as never)
    renderSection('models')

    expect(screen.getByRole('heading', { name: 'Reasoning profile' })).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('状态暂未同步')
    expect(screen.queryByText('Private provider details')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '重试' }))
    expect(refetch).toHaveBeenCalledOnce()
  })

  it('shows a safe read failure when there is no cached model information', () => {
    vi.mocked(useModelCapabilities).mockReturnValue({
      isLoading: false,
      isError: true,
      error: new Error('Private provider details'),
      refetch: vi.fn(),
    } as never)
    renderSection('models')

    expect(screen.getByRole('alert')).toHaveTextContent('读取失败')
    expect(screen.queryByText('Private provider details')).not.toBeInTheDocument()
    expect(screen.queryByText('模型能力信息不可用')).not.toBeInTheDocument()
  })

  it('labels conservative permission defaults as guidance rather than persisted settings', () => {
    renderSection('permissions')

    expect(screen.getByText('权限默认值指南')).toBeInTheDocument()
    expect(screen.getByText('指南，不是已保存设置')).toBeInTheDocument()
    expect(screen.getByText(/默认关闭 Web 搜索/)).toBeInTheDocument()
    expect(screen.getByText(/默认禁止安装依赖/)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: '数据与存储' })).not.toBeInTheDocument()
  })

  it('keeps storage guidance on its own page', () => {
    renderSection('data')

    expect(screen.getByRole('heading', { name: '数据与存储' })).toBeInTheDocument()
    expect(screen.getByText(/服务端数据库/)).toBeInTheDocument()
    expect(screen.queryByText('权限默认值指南')).not.toBeInTheDocument()
  })

  describe('Windows workspace permission repair', () => {
    const path = 'D:\\MO\\workspaces'
    let autoRepair: boolean | undefined
    let responseLost: boolean
    let os: string
    const writes: unknown[] = []

    beforeEach(() => {
      autoRepair = false
      responseLost = false
      os = 'windows'
      writes.length = 0
      const workspace = () => ({ configured: path, effective: 'D:\\MO\\fallback', fallback: true, note: null, auto_repair: autoRepair })
      vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
        const route = new URL(url, 'http://127.0.0.1:8000').pathname
        if (route === '/kernel/sandbox') return Response.json({ os, backend: 'sandbox', available: true, enforcement: 'full', shell: 'pwsh', notes: [] })
        if (route === '/kernel/runs') return Response.json({ items: [], workspaces: [] })
        if (route === '/repro/runs') return Response.json({ workspace_root_configured: true, workspace_root: workspace(), items: [] })
        if (route === '/repro/workspace-root/repair' && options?.method === 'POST') {
          const input = JSON.parse(String(options.body))
          writes.push(input)
          autoRepair = input.auto_repair
          if (responseLost) return Response.json({ detail: 'private data' }, { status: 503 })
          return Response.json({ ok: true, workspace_root: workspace() })
        }
        return new Response(null, { status: 404 })
      }))
    })

    afterEach(() => vi.unstubAllGlobals())

    function renderSandbox() {
      renderWithProviders(<MemoryRouter initialEntries={['/settings/sandbox']}><SettingsView section="sandbox" /></MemoryRouter>)
    }

    it('requires confirmation before saving opt-in for the exact configured root and can revoke it', async () => {
      renderSandbox()
      fireEvent.click(await screen.findByRole('button', { name: '开启启动时权限修复' }))
      expect(writes).toEqual([])
      expect(screen.getByText(/下次启动/)).toBeVisible()
      expect(screen.getByText(path)).toBeVisible()
      fireEvent.click(screen.getByRole('button', { name: '确认开启' }))
      const disable = await screen.findByRole('button', { name: '关闭启动时权限修复' })
      expect(writes).toEqual([{ path, confirm: true, auto_repair: true }])
      fireEvent.click(disable)
      await screen.findByRole('button', { name: '开启启动时权限修复' })
      expect(writes).toEqual([{ path, confirm: true, auto_repair: true }, { path, confirm: true, auto_repair: false }])
    })

    it('reconciles an uncertain opt-in without sending a second write', async () => {
      responseLost = true
      renderSandbox()
      fireEvent.click(await screen.findByRole('button', { name: '开启启动时权限修复' }))
      fireEvent.click(screen.getByRole('button', { name: '确认开启' }))
      const reload = await screen.findByRole('button', { name: '重新读取工作区设置' })
      expect(screen.getByRole('button', { name: '开启启动时权限修复' })).toBeDisabled()
      expect(screen.queryByText(/private data/)).not.toBeInTheDocument()
      fireEvent.click(reload)
      expect(await screen.findByRole('button', { name: '关闭启动时权限修复' })).toBeEnabled()
      expect(writes).toHaveLength(1)
    })

    it('hides permission repair controls for other platforms', async () => {
      os = 'linux'
      renderSandbox()
      await screen.findByText('linux · sandbox')
      expect(screen.queryByRole('button', { name: '开启启动时权限修复' })).not.toBeInTheDocument()
      expect(writes).toHaveLength(0)
    })

    it('keeps older servers read only to avoid treating consent as a manual repair', async () => {
      autoRepair = undefined
      renderSandbox()
      expect(await screen.findByText('服务未提供启动时权限修复设置。')).toBeVisible()
      expect(screen.queryByRole('button', { name: '开启启动时权限修复' })).not.toBeInTheDocument()
      expect(writes).toHaveLength(0)
    })
  })
})
