import { useState } from 'react'
import { BookOpen, Cpu, Database, GraduationCap, Info, KeyRound, Route, ShieldCheck, type LucideIcon } from 'lucide-react'

import { useModelCapabilities } from '@/api/models'
import { QueryState } from '@/components/common/QueryState'

import { ApiKeySettings } from './components/ApiKeySettings'
import { LearningPreferences } from './components/LearningPreferences'
import { ModelCapabilityList } from './components/ModelCapabilityList'
import { PermissionDefaults } from './components/PermissionDefaults'

const SECTIONS: Array<{ id: string; label: string; icon: LucideIcon; hue: string }> = [
  { id: 'settings-learning', label: '学习偏好', icon: GraduationCap, hue: 'm3-hue-blue' },
  { id: 'settings-keys', label: 'API 密钥', icon: KeyRound, hue: 'm3-hue-blue' },
  { id: 'settings-models', label: '模型', icon: Cpu, hue: 'm3-hue-violet' },
  { id: 'settings-routes', label: '模型分工', icon: Route, hue: 'm3-hue-amber' },
  { id: 'settings-permissions', label: '权限默认值', icon: ShieldCheck, hue: 'm3-hue-green' },
  { id: 'settings-data', label: '数据与存储', icon: Database, hue: 'm3-hue-rose' },
  { id: 'settings-about', label: '关于 MO', icon: Info, hue: 'm3-hue-code' },
]

export function SettingsView() {
  const capabilitiesQuery = useModelCapabilities()
  const [active, setActive] = useState(SECTIONS[0].id)

  const jump = (id: string) => {
    setActive(id)
    document.getElementById(id)?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
  }

  return (
    <div className="mo-settings-page m3-settings min-w-0">
      <nav className="m3-settings-nav" aria-label="设置分区">
        <h1 className="m3-settings-title">设置</h1>
        <ul>
          {SECTIONS.map((section) => {
            const Icon = section.icon
            return (
              <li key={section.id}>
                <button
                  type="button"
                  className="m3-settings-nav-item"
                  aria-current={active === section.id ? 'true' : undefined}
                  onClick={() => jump(section.id)}
                >
                  <span className={`m3-lead m3-lead--sm ${section.hue}`} aria-hidden><Icon /></span>
                  {section.label}
                </button>
              </li>
            )
          })}
        </ul>
      </nav>

      <div className="m3-settings-body">
        <LearningPreferences />
        <ApiKeySettings />
        <QueryState
          isLoading={capabilitiesQuery.isLoading}
          isError={capabilitiesQuery.isError}
          error={capabilitiesQuery.error}
          onRetry={() => void capabilitiesQuery.refetch()}
          isEmpty={!capabilitiesQuery.data}
          emptyTitle="模型能力信息不可用"
          emptyDescription="后端尚未返回安全的公开 profile 信息。"
        >
          {capabilitiesQuery.data && <ModelCapabilityList data={capabilitiesQuery.data} />}
        </QueryState>
        <PermissionDefaults />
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
      </div>
    </div>
  )
}
