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
    <div className="mo-settings-stack">
      <section className="mo-settings-section" aria-labelledby="model-profiles-title">
        <div className="mo-settings-section-head">
          <h2 id="model-profiles-title">模型能力</h2>
          <span>{data.profiles.length} 个公开 profile</span>
        </div>
        {data.profiles.length === 0 ? (
          <p className="mo-empty-line">后端尚未提供可用的模型 profile。</p>
        ) : (
          <ul className="mo-model-grid">
            {data.profiles.map((profile) => (
              <li key={profile.id} className="mo-model-card">
                <div className="mo-model-card-head">
                  <div className="min-w-0">
                    <h3>{profile.model_name}</h3>
                    <p className="mo-model-provider">{profile.provider}</p>
                  </div>
                  <span className={`ui-status ${profile.has_api_key ? 'is-done' : 'is-waiting'}`}>
                    <span className="ui-dot" aria-hidden="true" />
                    {profile.has_api_key ? '已配置' : '待配置'}
                  </span>
                </div>
                <div className="mo-model-caps">
                  {(Object.entries(profile.capabilities) as Array<[keyof ModelCapabilityFlags, boolean]>)
                    .filter(([, enabled]) => enabled)
                    .map(([capability]) => (
                      <span key={capability} className="mo-model-cap">{CAPABILITY_LABELS[capability]}</span>
                    ))}
                </div>
                <p className="mo-model-note">
                  {profile.has_api_key
                    ? profile.default_temperature !== null
                      ? `默认 temperature: ${profile.default_temperature}`
                      : null
                    : '在后端环境中配置该 profile 所需凭据并重启服务。此页不显示变量名或值。'}
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="mo-settings-section" aria-labelledby="default-routes-title">
        <div className="mo-settings-section-head">
          <h2 id="default-routes-title">默认能力路由</h2>
        </div>
        {Object.keys(data.default_routes).length === 0 ? (
          <p className="mo-empty-line">尚未声明默认路由。</p>
        ) : (
          <dl className="mo-route-list">
            {Object.entries(data.default_routes).map(([route, profileId]) => (
              <div key={route}>
                <dt>{route}</dt>
                <dd>{profilesById.get(profileId)?.model_name ?? '对应 profile 当前不可用'}</dd>
              </div>
            ))}
          </dl>
        )}
      </section>
    </div>
  )
}
