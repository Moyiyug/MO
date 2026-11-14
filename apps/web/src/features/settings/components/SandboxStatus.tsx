import { Globe, HardDrive, ShieldCheck, TerminalSquare } from 'lucide-react'

import { useKernelSandbox } from '@/api/kernel'
import { QueryState } from '@/components/common/QueryState'
import { KernelRunsPanel } from '@/features/kernel/KernelRunsPanel'

import { ReproWorkspaceSettings } from './ReproWorkspaceSettings'

const MODE_LABEL: Record<string, string> = {
  'read-only': '只读',
  'workspace-write': '工作区可写',
  'danger-full-access': '完全访问（无沙箱）',
}

function enforcementBadge(value: string) {
  if (value === 'full') return <span className="m3-badge m3-badge--ok">完整强制</span>
  if (value === 'partial') return <span className="m3-badge m3-badge--wait">部分强制</span>
  return <span className="m3-badge m3-badge--bad">未强制</span>
}

export function SandboxStatus() {
  const query = useKernelSandbox()
  const data = query.data
  return (
    <section id="settings-sandbox" className="m3-settings-section mo-settings-section" aria-labelledby="sandbox-title">
      <div className="m3-settings-head">
        <h2 id="sandbox-title" className="m3-settings-h2">沙箱状态</h2>
        <span className="m3-badge">只读状态</span>
      </div>
      <p className="m3-settings-lead">Agent 内核执行命令时使用的隔离方式与网络白名单，由服务端实时探测。</p>
      <QueryState
        isLoading={query.isLoading}
        isError={query.isError}
        error={query.error}
        onRetry={() => void query.refetch()}
        isEmpty={!data}
        emptyTitle="Agent 内核未启用"
        emptyDescription="服务端未开启 MO_AGENT_KERNEL，当前使用旧执行路径，没有内核沙箱。"
      >
        {data ? (
          <div className="m3-card m3-settings-card" data-testid="sandbox-status">
            <div className="m3-settings-row m3-settings-row--top">
              <span className="m3-lead m3-lead--sm m3-hue-green" aria-hidden><ShieldCheck /></span>
              <div className="min-w-0 flex-1">
                <h3 className="m3-settings-row-title">文件隔离</h3>
                <p className="m3-settings-row-sub">
                  默认模式：{MODE_LABEL[data.effective_default_mode] ?? data.effective_default_mode}
                  {data.available ? '' : '（沙箱不可用，已降级为只读）'}
                </p>
              </div>
              {enforcementBadge(data.available ? data.enforcement : 'none')}
            </div>
            <div className="m3-settings-row m3-settings-row--top">
              <span className="m3-lead m3-lead--sm m3-hue-blue" aria-hidden><HardDrive /></span>
              <div className="min-w-0 flex-1">
                <h3 className="m3-settings-row-title">平台与后端</h3>
                <p className="m3-settings-row-sub">
                  {data.os} · {data.backend}
                  {data.landlock_abi ? ` · Landlock ABI ${data.landlock_abi}` : ''}
                </p>
                {data.notes.length ? (
                  <ul className="m3-settings-bullets">{data.notes.map((n) => <li key={n}>{n}</li>)}</ul>
                ) : null}
              </div>
            </div>
            <div className="m3-settings-row m3-settings-row--top">
              <span className="m3-lead m3-lead--sm m3-hue-violet" aria-hidden><TerminalSquare /></span>
              <div className="min-w-0 flex-1">
                <h3 className="m3-settings-row-title">命令 Shell</h3>
                <p className="m3-settings-row-sub">{data.shell}</p>
              </div>
            </div>
            {data.network ? (
              <div className="m3-settings-row m3-settings-row--top">
                <span className="m3-lead m3-lead--sm m3-hue-amber" aria-hidden><Globe /></span>
                <div className="min-w-0 flex-1">
                  <h3 className="m3-settings-row-title">网络白名单</h3>
                  <p className="m3-settings-row-sub">
                    白名单内主机自动放行；其他主机每次都要你确认。部分强制：只拦截遵守代理设置的程序。
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1" aria-label="白名单主机">
                    {data.network.whitelist.map((h) => <span key={h} className="m3-chip">{h}</span>)}
                  </div>
                </div>
                {enforcementBadge(data.network.enforcement)}
              </div>
            ) : null}
          </div>
        ) : null}
        {data ? <KernelRunsPanel /> : null}
      </QueryState>
      {data?.os === 'windows' && !query.isError ? <ReproWorkspaceSettings /> : null}
    </section>
  )
}
