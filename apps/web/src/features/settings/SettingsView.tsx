import { BookOpen } from 'lucide-react'
import { NavLink } from 'react-router-dom'

import { useModelCapabilities } from '@/api/models'
import { routePaths } from '@/app/routePaths'
import { QueryState } from '@/components/common/QueryState'
import { WorkspaceHeader } from '@/components/common/WorkspaceHeader'

import { isSettingsSection, SETTINGS_SECTIONS } from './settingsSections'
import { ApiKeySettings } from './components/ApiKeySettings'
import { LearningPreferences } from './components/LearningPreferences'
import { MemorySettings } from './components/MemorySettings'
import { NetworkSettings } from './components/NetworkSettings'
import { ModelCapabilityList } from './components/ModelCapabilityList'
import { PermissionDefaults } from './components/PermissionDefaults'
import { SandboxStatus } from './components/SandboxStatus'

export function SettingsView({ section }: { section: string }) {
  const active = isSettingsSection(section) ? section : 'learning'
  const needsModels = active === 'models' || active === 'routes'
  const capabilitiesQuery = useModelCapabilities({ enabled: needsModels })

  return (
    <div className="mo-settings-page m3-settings min-w-0">
      <nav className="m3-settings-nav" aria-label="设置分区">
        <WorkspaceHeader title="设置" titleClassName="m3-settings-title" />
        <ul>
          {SETTINGS_SECTIONS.map((item) => {
            const Icon = item.icon
            return (
              <li key={item.slug}>
                <NavLink to={routePaths.settingsSection(item.slug)} className="m3-settings-nav-item" end>
                  <span className={`m3-lead m3-lead--sm ${item.hue}`} aria-hidden><Icon /></span>
                  {item.label}
                </NavLink>
              </li>
            )
          })}
        </ul>
      </nav>

      <div className="m3-settings-body">
        {active === 'learning' ? <LearningPreferences /> : null}
        {active === 'memory' ? <MemorySettings /> : null}
        {active === 'keys' ? <ApiKeySettings /> : null}
        {active === 'network' ? <NetworkSettings /> : null}
        {needsModels ? (
          <QueryState
            isLoading={capabilitiesQuery.isLoading}
            isError={capabilitiesQuery.isError}
            error={capabilitiesQuery.error}
            hasData={Boolean(capabilitiesQuery.data)}
            onRetry={() => void capabilitiesQuery.refetch()}
            isEmpty={!capabilitiesQuery.data}
            emptyTitle="模型能力信息不可用"
            emptyDescription="后端尚未返回安全的公开 profile 信息。"
          >
            {capabilitiesQuery.data ? <ModelCapabilityList data={capabilitiesQuery.data} part={active === 'routes' ? 'routes' : 'models'} /> : null}
          </QueryState>
        ) : null}
        {active === 'permissions' ? <PermissionDefaults part="permissions" /> : null}
        {active === 'sandbox' ? <SandboxStatus /> : null}
        {active === 'data' ? <PermissionDefaults part="data" /> : null}
        {active === 'about' ? <AboutSettings /> : null}
      </div>
    </div>
  )
}

function AboutSettings() {
  return (
    <section id="settings-about" className="m3-settings-section" aria-labelledby="settings-about-title">
      <h2 id="settings-about-title" className="m3-settings-h2">关于 MO</h2>
      <div className="m3-card m3-settings-card">
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><BookOpen /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">MO 研究助手</p>
            <p className="m3-settings-row-sub">笔记本学习、研究任务与报告。界面采用 Material 3 风格。</p>
          </div>
        </div>
      </div>
    </section>
  )
}
