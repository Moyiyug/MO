import { Check, Clock } from 'lucide-react'

import type { ModelCapabilitiesResponse, ModelCapabilityFlags } from '@/types'

import { profilePurpose, providerLabel, ROUTE_LABELS, temperatureLabel } from './modelLabels'

const CAPABILITY_LABELS: Record<keyof ModelCapabilityFlags, string> = {
  text: '文本',
  reasoning: '推理',
  vision: '视觉',
  video: '视频',
  tool_calling: '工具调用',
  json_mode: '结构化输出',
  long_context: '长上下文',
}

export function ModelCapabilityList({ data, part }: { data: ModelCapabilitiesResponse; part: 'models' | 'routes' }) {
  const profilesById = new Map(data.profiles.map((profile) => [profile.id, profile]))
  // Routes grouped by the profile that serves them, so each model is listed once with its uses.
  const routeGroups = new Map<string, string[]>()
  for (const [route, profileId] of Object.entries(data.default_routes)) {
    routeGroups.set(profileId, [...(routeGroups.get(profileId) ?? []), route])
  }
  return (
    <>
      {part === 'models' ? (
      <section id="settings-models" className="m3-settings-section mo-settings-section" aria-labelledby="model-profiles-title">
        <div className="m3-settings-head">
          <h2 id="model-profiles-title" className="m3-settings-h2">模型</h2>
          <span className="m3-settings-meta">共 {data.profiles.length} 个模型</span>
        </div>
        <p className="m3-settings-lead">MO 可用的模型和它们各自擅长的事。Key 在「API 密钥」里填写。</p>
        {data.profiles.length === 0 ? (
          <p className="m3-empty-desc">还没有可用的模型。</p>
        ) : (
          <ul className="m3-card m3-settings-card">
            {data.profiles.map((profile) => {
              const caps = (Object.entries(profile.capabilities) as Array<[keyof ModelCapabilityFlags, boolean]>)
                .filter(([, enabled]) => enabled)
              const style = temperatureLabel(profile.default_temperature)
              return (
                <li key={profile.id} className="m3-settings-row m3-model-row">
                  <div className="min-w-0 flex-1">
                    <p className="m3-model-purpose">{profilePurpose(profile, data)}</p>
                    <div className="m3-model-name">
                      <h3>{profile.model_name}</h3>
                      <span className="m3-settings-row-sub">{providerLabel(profile.provider)}</span>
                    </div>
                    <div className="m3-model-caps">
                      {caps.map(([capability]) => (
                        <span key={capability} className="m3-badge">{CAPABILITY_LABELS[capability]}</span>
                      ))}
                    </div>
                    {profile.has_api_key ? (
                      style ? <p className="m3-settings-row-sub m3-model-note">{style}</p> : null
                    ) : (
                      <p className="m3-settings-row-sub m3-model-note">尚未接入：在「API 密钥」里填写对应服务商的 Key 后即可使用。</p>
                    )}
                  </div>
                  <span className={`m3-badge ${profile.has_api_key ? 'm3-badge--primary' : 'm3-badge--wait'}`}>
                    {profile.has_api_key ? <Check aria-hidden /> : <Clock aria-hidden />}
                    {profile.has_api_key ? '已配置' : '待配置'}
                  </span>
                </li>
              )
            })}
          </ul>
        )}
      </section>
      ) : null}

      {part === 'routes' ? (
      <section id="settings-routes" className="m3-settings-section mo-settings-section" aria-labelledby="default-routes-title">
        <h2 id="default-routes-title" className="m3-settings-h2">模型分工</h2>
        <p className="m3-settings-lead">规划、写报告、看图和检索分别交给哪个模型。</p>
        {routeGroups.size === 0 ? (
          <p className="m3-empty-desc">尚未设置模型分工。</p>
        ) : (
          <ul className="m3-card m3-settings-card">
            {[...routeGroups].map(([profileId, routes]) => {
              const profile = profilesById.get(profileId)
              return (
                <li key={profileId} className="m3-settings-row m3-settings-row--top">
                  <div className="m3-route-model">
                    <p className="m3-settings-row-title">{profile ? profilePurpose(profile, data) : '不可用'}</p>
                    <p className="m3-settings-row-sub">{profile?.model_name ?? '对应模型当前不可用'}</p>
                  </div>
                  <div className="m3-route-uses">
                    {routes.map((route) => (
                      <span key={route} className="m3-badge" title={route}>{ROUTE_LABELS[route] ?? route}</span>
                    ))}
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </section>
      ) : null}
    </>
  )
}
