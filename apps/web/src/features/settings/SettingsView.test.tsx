import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useModelCapabilities } from '@/api/models'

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
})
