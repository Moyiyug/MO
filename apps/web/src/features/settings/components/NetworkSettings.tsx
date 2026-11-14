import { useId, useState } from 'react'
import { AlertTriangle, CheckCircle2, Globe, Loader2, Radar, ShieldCheck, Sparkles, XCircle } from 'lucide-react'

import { MOError } from '@/api/client'
import {
  useDetectNetwork,
  useNetworkSettings,
  useSaveNetworkSettings,
  type NetworkMode,
  type NetworkReport,
  type NetworkTarget,
  type NetworkSettingsInput,
} from '@/api/network'
import { QueryState } from '@/components/common/QueryState'

const MODES: { value: NetworkMode; label: string; description: string }[] = [
  { value: 'auto', label: '自动（推荐）', description: '有环境变量代理就用它，否则直连；检测到 Clash TUN（fake-ip）时自动放行。' },
  { value: 'direct', label: '直连', description: '忽略所有代理，适合国内网络或 TUN 已接管全部流量。' },
  { value: 'system', label: '系统代理', description: '使用启动 MO 时的 HTTPS_PROXY / ALL_PROXY 环境变量。' },
  { value: 'custom', label: '自定义代理', description: '手动填写，例如 Clash 的 http://127.0.0.1:7890 或 socks5h://127.0.0.1:7897。' },
]

const STATUS: Record<NetworkTarget['status'], { text: string; tone: 'ok' | 'warn' | 'error' }> = {
  ok: { text: '可访问', tone: 'ok' },
  rate_limited: { text: '限流', tone: 'warn' },
  timeout: { text: '超时', tone: 'error' },
  proxy_unreachable: { text: '代理不可达', tone: 'error' },
  unreachable: { text: '无法连接', tone: 'error' },
  http_error: { text: '服务异常', tone: 'warn' },
}

function detailOf(error: unknown, fallback: string): string {
  if (error instanceof MOError && typeof error.detail === 'string' && error.status < 500) return error.detail
  return fallback
}

function TargetRow({ t }: { t: NetworkTarget }) {
  const blocked = t.guard_blocked
  const s = blocked ? { text: 'fake-ip 被拦', tone: 'warn' as const } : STATUS[t.status] ?? STATUS.unreachable
  const Icon = s.tone === 'ok' ? CheckCircle2 : s.tone === 'warn' ? AlertTriangle : XCircle
  return (
    <li className="m3-net-target" data-target={t.id} data-status={blocked ? 'fake_ip_blocked' : t.status}>
      <div className="min-w-0 flex-1">
        <p className="m3-settings-row-title">{t.label}{t.fake_ip ? <span className="m3-badge m3-net-fake">198.18.x</span> : null}</p>
        <p className="m3-settings-row-sub">{t.purpose}</p>
      </div>
      <span className="m3-net-latency">{t.latency_ms != null ? `${t.latency_ms} ms` : '—'}</span>
      <span className={`m3-key-result m3-key-result--${s.tone} m3-net-status`}><Icon aria-hidden />{s.text}</span>
    </li>
  )
}

function Report({ report }: { report: NetworkReport }) {
  return (
    <div className="m3-card m3-settings-card m3-net-report" aria-label="检测结果">
      <div className="m3-settings-row m3-settings-row--top">
        <span className="m3-settings-row-icon" aria-hidden><Radar /></span>
        <div className="min-w-0 flex-1">
          <p className="m3-settings-row-title">检测结果 · 当前走 {report.proxy_in_use}</p>
          <p className="m3-settings-row-sub">
            {report.fake_ip_detected ? '检测到 TUN / fake-ip：github.com 解析到 198.18.x.x。' : 'DNS 正常，未检测到 fake-ip。'}
            {report.env_proxy ? ` 环境变量代理：${report.env_proxy}。` : ' 环境变量里没有代理。'}
            {report.local_proxies.length
              ? ` 本机代理端口：${report.local_proxies.map((p) => `${p.port}（${p.label}）`).join('、')}。`
              : ' 常见代理端口（7890、7897、1080、10808 等）都没有在监听。'}
          </p>
        </div>
      </div>
      <ul className="m3-net-targets">{report.targets.map((t) => <TargetRow key={t.id} t={t} />)}</ul>
      <div className="m3-notice m3-notice--info m3-net-rec" role="note">
        <Sparkles aria-hidden />
        <div>
          <p className="m3-settings-row-title">推荐：{MODES.find((m) => m.value === report.recommendation.mode)?.label}{report.recommendation.proxy_url ? ` · ${report.recommendation.proxy_url}` : ''}{report.recommendation.trust_fake_ip ? ' · 信任 fake-ip' : ''}</p>
          <small>{report.recommendation.reason}</small>
        </div>
      </div>
    </div>
  )
}

export function NetworkSettings() {
  const query = useNetworkSettings()
  const save = useSaveNetworkSettings()
  const detect = useDetectNetwork()
  const proxyId = useId()
  const rangesId = useId()
  const [draftRanges, setRanges] = useState<string | null>(null)
  const [draftMode, setMode] = useState<NetworkMode | null>(null)
  const [draftProxy, setProxy] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)
  const [report, setReport] = useState<NetworkReport | null>(null)
  const server = query.data
  const mode: NetworkMode = draftMode ?? server?.mode ?? 'auto'
  const proxy = draftProxy ?? server?.proxy_url ?? ''
  const ranges = draftRanges ?? server?.fake_ip_ranges ?? ''

  const busy = save.isPending || detect.isPending
  const persist = (next: NetworkSettingsInput, okText: string) => {
    setNotice(null)
    save.mutate(next, {
      onSuccess: () => {
        setNotice({ tone: 'ok', text: okText })
        if (next.fake_ip_ranges !== undefined) setRanges((draft) => draft === next.fake_ip_ranges ? null : draft)
      },
      onError: (e) => setNotice({ tone: 'error', text: detailOf(e, '保存失败，请稍后重试。') }),
    })
  }
  const onMode = (value: NetworkMode) => {
    setMode(value)
    if (value !== 'custom') persist({ mode: value, proxy_url: proxy, trust_fake_ip: server?.trust_fake_ip ?? null }, '已保存，立即生效。')
  }
  const onDetect = () => {
    setNotice(null)
    detect.mutate(undefined, { onSuccess: setReport, onError: () => setNotice({ tone: 'error', text: '检测没有完成，请确认 MO 服务在运行后重试。' }) })
  }
  const onApply = () => {
    if (!report || !server) return
    setNotice(null)
    save.mutate({ mode: report.recommendation.mode, proxy_url: report.recommendation.proxy_url, trust_fake_ip: report.recommendation.trust_fake_ip, fake_ip_ranges: server.fake_ip_ranges }, {
      onSuccess: () => { setMode(null); setProxy(null); setNotice({ tone: 'ok', text: '已应用本次建议，自定义网段保持不变。' }) },
      onError: (e) => setNotice({ tone: 'error', text: detailOf(e, '应用失败，请稍后重试。') }),
    })
  }
  const trust = server?.effective_trust_fake_ip ?? false

  return (
    <section id="settings-network" className="m3-settings-section" aria-labelledby="settings-network-title">
      <h2 id="settings-network-title" className="m3-settings-h2">网络</h2>
      <p className="m3-settings-lead">检查服务连接，按需要调整代理。检测本身不会更改设置。</p>
      {server && <div className="m3-card m3-settings-connection"><span className="m3-lead m3-hue-blue" aria-hidden><Globe /></span><div><p className="m3-settings-row-sub">当前连接方式</p><p className="m3-settings-row-title">{MODES.find((item) => item.value === server.mode)?.label}</p><p className="m3-settings-row-sub">{server.effective_proxy ?? '直连'} · 修改后立即生效</p></div></div>}

      <div className="m3-net-actions">
        <button type="button" className="m3-btn m3-btn--filled" onClick={onDetect} disabled={busy}>
          {detect.isPending ? <Loader2 className="animate-spin" aria-hidden /> : <Radar aria-hidden />}
          {detect.isPending ? '正在检测…' : '检测网络'}
        </button>
      </div>
      {notice && (
        <p className={`m3-key-result m3-key-result--${notice.tone}`} role={notice.tone === 'error' ? 'alert' : 'status'}>
          {notice.tone === 'ok' ? <CheckCircle2 aria-hidden /> : <XCircle aria-hidden />}
          <span>{notice.text}</span>
        </p>
      )}
      {report ? <Report report={report} /> : null}
      {report ? <button type="button" className="m3-btn m3-btn--tonal" onClick={onApply} disabled={busy || !server}><Sparkles aria-hidden />应用本次建议</button> : null}

      <details className="m3-settings-disclosure m3-settings-advanced"><summary>高级连接设置<span>代理、信任范围与自定义网段</span></summary>
      <QueryState isLoading={query.isLoading} isError={query.isError} error={query.error} onRetry={() => void query.refetch()} isEmpty={!server} emptyTitle="暂时读不到网络设置" emptyDescription="请确认 MO 服务在运行。">
        <div className="m3-card m3-settings-card">
          <div className="m3-settings-row m3-settings-row--top m3-settings-row--stack">
            <span className="m3-settings-row-icon" aria-hidden><Globe /></span>
            <div className="min-w-0 flex-1">
              <p className="m3-settings-row-title">代理模式</p>
              <p className="m3-settings-row-sub">当前生效：{server?.effective_proxy ?? '直连'}{server?.env_proxy ? ` · 环境变量代理 ${server.env_proxy}` : ''}</p>
            </div>
            <div className="m3-settings-row-control">
              <fieldset className="m3-lens m3-lens--list" role="radiogroup" aria-label="代理模式" disabled={busy}>
                {MODES.map((m) => (
                  <label key={m.value} className="m3-lens-option">
                    <input type="radio" name="net-mode" value={m.value} checked={mode === m.value} onChange={() => onMode(m.value)} aria-label={m.label} />
                    <span>{m.label}</span>
                    <small>{m.description}</small>
                  </label>
                ))}
              </fieldset>
              {mode === 'custom' && (
                <form
                  className="m3-key-form m3-net-proxy"
                  onSubmit={(e) => { e.preventDefault(); persist({ mode: 'custom', proxy_url: proxy, trust_fake_ip: server?.trust_fake_ip ?? null }, '已保存代理地址，立即生效。') }}
                >
                  <div className="m3-field m3-key-field">
                    <label htmlFor={proxyId}>代理地址</label>
                    <input id={proxyId} value={proxy} onChange={(e) => setProxy(e.target.value)} placeholder="http://127.0.0.1:7890" spellCheck={false} autoComplete="off" disabled={busy} />
                  </div>
                  <div className="m3-key-actions">
                    <button type="submit" className="m3-btn m3-btn--filled" disabled={busy || !proxy.trim()}>保存</button>
                  </div>
                </form>
              )}
            </div>
          </div>
          <div className="m3-settings-row">
            <span className="m3-settings-row-icon" aria-hidden><ShieldCheck /></span>
            <div className="min-w-0 flex-1">
              <p className="m3-settings-row-title">信任 fake-ip（Clash TUN）</p>
              <p className="m3-settings-row-sub">
                只放行解析到 fake-ip 假地址的域名（198.18.0.0/15、2001:2::/48、fdfe:dcba:9876::/64、fc00::/18、检测学到的和下方自定义网段）；直接写 IP 的网址、内网和本机地址仍然拦截。
                {server?.trust_fake_ip == null ? (trust ? ' 当前：自动开启。' : ' 当前：跟随自动检测（未开启）。') : ''}
              </p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={trust}
              className="m3-switch"
              aria-label="信任 fake-ip"
              disabled={busy || !server}
              onClick={() => server && persist({ mode: server.mode, proxy_url: server.proxy_url, trust_fake_ip: !trust }, trust ? '已关闭 fake-ip 放行。' : '已开启 fake-ip 放行，立即生效。')}
            />
          </div>
          <form
            className="m3-key-form m3-net-ranges"
            onSubmit={(e) => {
              e.preventDefault()
              if (!server) return
              persist({ mode: server.mode, proxy_url: server.proxy_url, trust_fake_ip: server.trust_fake_ip, fake_ip_ranges: ranges }, '已保存自定义 fake-ip 网段，立即生效。')
            }}
          >
            <div className="m3-field m3-key-field">
              <label htmlFor={rangesId}>自定义 fake-ip 网段（可选）</label>
              <input id={rangesId} value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="例如 28.0.0.0/8, 100.64.0.0/10" spellCheck={false} autoComplete="off" disabled={busy || !server} />
            </div>
            {server?.learned_fake_ip_ranges ? <small className="m3-settings-row-sub">检测已自动识别：{server.learned_fake_ip_ranges}</small> : null}
            <div className="m3-key-actions">
              <button type="submit" className="m3-btn m3-btn--tonal" disabled={busy || !server || ranges === (server?.fake_ip_ranges ?? '')}>保存网段</button>
            </div>
          </form>
        </div>
      </QueryState>
      </details>
      <details className="m3-settings-disclosure m3-settings-help"><summary>配合 Clash 使用</summary>
        <div>
          <small>TUN 模式：选「自动」并保持 fake-ip 放行即可。全局 / 规则模式（不开 TUN）：选「自定义代理」，填 Clash 的混合端口（Clash Verge 默认 7897，Clash for Windows 默认 7890）。DeepSeek 和通义等国内服务始终直连。</small>
        </div>
      </details>
    </section>
  )
}
