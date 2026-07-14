import { useModelCapabilities } from '@/api/models'
import { QueryState } from '@/components/common/QueryState'

import { ModelCapabilityList } from './components/ModelCapabilityList'
import { PermissionDefaults } from './components/PermissionDefaults'

export function SettingsView() {
  const capabilitiesQuery = useModelCapabilities()
  return <QueryState
    isLoading={capabilitiesQuery.isLoading}
    isError={capabilitiesQuery.isError}
    error={capabilitiesQuery.error}
    onRetry={() => void capabilitiesQuery.refetch()}
    isEmpty={!capabilitiesQuery.data}
    emptyTitle="模型能力信息不可用"
    emptyDescription="后端尚未返回安全的公开 profile 信息。"
  >
    {capabilitiesQuery.data && <main className="mo-page-shell min-w-0 py-6">
      <header className="border-t-2 border-blue-700 pt-5"><p className="font-mono text-xs uppercase text-blue-700">SETTINGS / READ ONLY</p><h1 className="mt-2 text-2xl font-semibold">设置与能力</h1><p className="mt-2 max-w-3xl text-sm text-[var(--mo-ink-muted)]">此页仅读展示后端公开能力与保守使用指南，不读取或显示敏感连接或凭据信息。</p></header>
      <div className="mt-7"><ModelCapabilityList data={capabilitiesQuery.data} /></div>
      <div className="mt-8"><PermissionDefaults /></div>
    </main>}
  </QueryState>
}
