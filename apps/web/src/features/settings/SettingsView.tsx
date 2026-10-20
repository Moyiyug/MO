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
    {capabilitiesQuery.data && <div className="mo-page-shell mo-settings-page min-w-0 py-6">
      <header className="mo-page-head"><div><h1>设置与能力</h1><p>只读展示后端公开的模型能力与保守使用指南，不读取或显示敏感连接或凭据信息。</p></div></header>
      <ModelCapabilityList data={capabilitiesQuery.data} />
      <PermissionDefaults />
    </div>}
  </QueryState>
}
