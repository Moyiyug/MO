import { AlertTriangle, CheckCircle2 } from 'lucide-react'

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
  return <div className="space-y-6">
    <section aria-labelledby="model-profiles-title"><div className="flex flex-wrap items-end justify-between gap-3"><div><p className="font-mono text-xs uppercase text-blue-700">MODEL PROFILES</p><h2 id="model-profiles-title" className="mt-2 text-lg font-semibold">模型能力</h2></div><span className="text-sm text-[var(--mo-ink-muted)]">{data.profiles.length} 个公开 profile</span></div>
      {data.profiles.length === 0 ? <p className="mt-4 border border-dashed border-[var(--mo-line)] p-4 text-sm text-amber-800">后端尚未提供可用的模型 profile。</p> : <ol className="mt-4 divide-y divide-[var(--mo-line)] border-y border-[var(--mo-line)]">{data.profiles.map((profile, index) => <li key={profile.id} className="grid gap-4 py-5 md:grid-cols-[3rem_minmax(0,1fr)_auto]"><span className="font-mono text-xs text-blue-700">M-{String(index + 1).padStart(2, '0')}</span><div className="min-w-0"><div className="flex flex-wrap items-center gap-2"><h3 className="font-medium">{profile.model_name}</h3><span className="border border-[var(--mo-line)] px-2 py-0.5 text-xs text-[var(--mo-ink-muted)]">{profile.provider}</span></div><div className="mt-3 flex flex-wrap gap-2">{(Object.entries(profile.capabilities) as Array<[keyof ModelCapabilityFlags, boolean]>).filter(([, enabled]) => enabled).map(([capability]) => <span key={capability} className="border border-blue-200 bg-blue-50 px-2 py-1 text-xs text-blue-900">{CAPABILITY_LABELS[capability]}</span>)}</div>{profile.default_temperature !== null && <p className="mt-2 text-xs text-[var(--mo-ink-muted)]">默认 temperature: {profile.default_temperature}</p>}</div><div className={profile.has_api_key ? 'flex items-center gap-2 text-sm text-emerald-800' : 'max-w-xs text-sm text-amber-900'}>{profile.has_api_key ? <><CheckCircle2 className="h-4 w-4" aria-hidden /><span>已配置</span></> : <><p className="flex items-center gap-2 font-medium"><AlertTriangle className="h-4 w-4" aria-hidden />待配置</p><p className="mt-1 text-xs">在后端环境中配置该 profile 所需凭据并重启服务。此页不显示变量名或值。</p></>}</div></li>)}</ol>}
    </section>

    <section className="border-t border-[var(--mo-line)] pt-5" aria-labelledby="default-routes-title"><h2 id="default-routes-title" className="text-base font-semibold">默认能力路由</h2>{Object.keys(data.default_routes).length === 0 ? <p className="mt-2 text-sm text-[var(--mo-ink-muted)]">尚未声明默认路由。</p> : <dl className="mt-3 grid gap-3 sm:grid-cols-2">{Object.entries(data.default_routes).map(([route, profileId]) => <div key={route} className="border border-[var(--mo-line)] p-3"><dt className="font-mono text-xs text-blue-700">{route}</dt><dd className="mt-1 text-sm">{profilesById.get(profileId)?.model_name ?? '对应 profile 当前不可用'}</dd></div>)}</dl>}</section>
  </div>
}
