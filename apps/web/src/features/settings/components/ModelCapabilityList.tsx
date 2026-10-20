import { Check, Clock } from 'lucide-react'

import type { ModelCapabilitiesResponse, ModelCapabilityFlags } from '@/types'

const CAPABILITY_LABELS: Record<keyof ModelCapabilityFlags, string> = {
  text: '文本',
  reasoning: '推理',
  vision: '视觉',
  video: '视频',
  tool_calling: '工具调用',
  json_mode: 'JSON 模式',
  long_context: '长上下文',
}

export function ModelCapabilityList({ data }: { data: ModelCapabilitiesResponse }) {
  const profilesById = new Map(data.profiles.map((profile) => [profile.id, profile]))
  return (
    <>
      <section id="settings-models" className="m3-settings-section mo-settings-section" aria-labelledby="model-profiles-title">
        <div className="m3-settings-head">
          <h2 id="model-profiles-title" className="m3-settings-h2">模型</h2>
          <span className="m3-settings-meta">{data.profiles.length} 个公开 profile</span>
        </div>
        <p className="m3-settings-lead">后端公开的模型 profile 与能力；凭据由服务端管理，此页只读。</p>
        {data.profiles.length === 0 ? (
          <p className="m3-empty-desc">后端尚未提供可用的模型 profile。</p>
        ) : (
          <ul className="m3-card m3-settings-card">
            {data.profiles.map((profile) => {
              const caps = (Object.entries(profile.capabilities) as Array<[keyof ModelCapabilityFlags, boolean]>)
                .filter(([, enabled]) => enabled)
              const note = profile.has_api_key
                ? profile.default_temperature !== null
                  ? `默认 temperature: ${profile.default_temperature}`
                  : null
                : '在后端环境中配置该 profile 所需凭据并重启服务。此页不显示变量名或值。'
              return (
                <li key={profile.id} className="m3-settings-row m3-model-row">
                  <div className="min-w-0 flex-1">
                    <div className="m3-model-name">
                      <h3>{profile.model_name}</h3>
                      <span className="m3-settings-row-sub">{profile.provider}</span>
                    </div>
                    <div className="m3-model-caps">
                      {caps.map(([capability]) => (
                        <span key={capability} className="m3-badge">{CAPABILITY_LABELS[capability]}</span>
                      ))}
                    </div>
                    {note && <p className="m3-settings-row-sub m3-model-note">{note}</p>}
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

      <section id="settings-routes" className="m3-settings-section mo-settings-section" aria-labelledby="default-routes-title">
        <h2 id="default-routes-title" className="m3-settings-h2">默认能力路由</h2>
        <p className="m3-settings-lead">对话、规划、报告和向量化分别用哪个模型。</p>
        {Object.keys(data.default_routes).length === 0 ? (
          <p className="m3-empty-desc">尚未声明默认路由。</p>
        ) : (
          <dl className="m3-card m3-settings-card m3-route-list">
            {Object.entries(data.default_routes).map(([route, profileId]) => (
              <div key={route} className="m3-settings-row">
                <dt>{route}</dt>
                <dd>{profilesById.get(profileId)?.model_name ?? '对应 profile 当前不可用'}</dd>
              </div>
            ))}
          </dl>
        )}
      </section>
    </>
  )
}
