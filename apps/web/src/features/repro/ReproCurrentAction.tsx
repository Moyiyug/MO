import { ArrowRight, CirclePause, FlaskConical, ShieldCheck } from 'lucide-react'
import type { ReactNode } from 'react'

import type { ReproRun } from '@/api/repro'

import { STAGE_ZH } from './reproView'

export type ReproWorkbenchTab = 'overview' | 'records' | 'results'
const REPRO_TABS = [
  { id: 'overview', label: '概览' }, { id: 'records', label: '运行记录' }, { id: 'results', label: '结果与证据' },
] as const

function currentActionCopy(run: ReproRun, pending: boolean) {
  if (pending) return { title: '需要你的决定', detail: '核对本次操作的对象与范围，再选择如何继续。' }
  if (run.readonly) return { title: '查看历史结果', detail: '保留当时的记录；不会自动恢复进程或重跑命令。' }
  switch (run.status) {
    case 'awaiting_approval': return { title: '审阅这次复现计划', detail: '核对目标、环境、授权与限制。批准后仍需单独开始执行。' }
    case 'approved': return { title: '计划已批准，等待开始', detail: '尚未开始运行。确认准备就绪后，可显式开始执行。' }
    case 'running': return { title: run.stage_zh ?? STAGE_ZH[run.stage] ?? '正在执行', detail: '当前运行记录持续更新，可切换查看步骤与输出。' }
    case 'preparing': return { title: '正在准备复现', detail: '正在核对来源与运行条件，计划就绪后交由你审阅。' }
    case 'pending': return { title: '等待开始准备', detail: '请求已进入队列，尚无可确认的执行结果。' }
    case 'needs_user': return { title: '等待补充条件', detail: '请查看服务端列出的待确认条件与可用操作。' }
    case 'blocked': case 'failed': return { title: '本次尝试需要处理', detail: '先核对阻断原因。可用的修订或恢复操作会显示在下方。' }
    case 'done': return { title: '本轮已结束，查看验证范围', detail: '运行结束不等于目标验证通过，请结合结果与证据判断。' }
    case 'interrupted': return { title: '运行已中断', detail: '保留已记录的步骤；未确认完成的命令不会自动重跑。' }
    default: return { title: '查看本次尝试', detail: '保留当前记录，仅提供服务端确认可用的操作。' }
  }
}

export function ReproCurrentAction({ run, pending, pendingTitle, children }: { run: ReproRun; pending: boolean; pendingTitle?: string; children: ReactNode }) {
  const copy = currentActionCopy(run, pending)
  const Icon = pending ? CirclePause : run.status === 'awaiting_approval' || run.status === 'approved' ? ShieldCheck : FlaskConical
  return <section className="repro-current-card" aria-label="当前操作" data-testid="repro-current-action" data-pending={pending || undefined}>
    <header className="repro-current-heading">
      <span className="repro-current-icon"><Icon aria-hidden="true" size={24} /></span>
      <div>{!pending ? <p className="repro-current-eyebrow">当前重点</p> : null}<h2 id="repro-current-heading" tabIndex={-1}>{pendingTitle ?? copy.title}</h2>{!pending ? <p>{copy.detail}</p> : null}</div>
    </header>
    {children}
  </section>
}

export function ReproWorkbenchTabs({ selected, onSelect }: { selected: ReproWorkbenchTab; onSelect: (tab: ReproWorkbenchTab) => void }) {
  return <div className="repro-workbench-tabs" role="tablist" aria-label="复现工作台内容" data-tab={selected}>
    <span className="repro-workbench-tab-indicator" aria-hidden="true" />
    {REPRO_TABS.map((tab, index) => <button key={tab.id} type="button" role="tab" id={`repro-tab-${tab.id}`}
      aria-controls={`repro-panel-${tab.id}`} aria-selected={selected === tab.id} tabIndex={selected === tab.id ? 0 : -1}
      onClick={() => onSelect(tab.id)} onKeyDown={(event) => {
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? 2 : event.key === 'ArrowRight' ? (index + 1) % 3 : event.key === 'ArrowLeft' ? (index + 2) % 3 : null
        if (next === null) return
        event.preventDefault()
        onSelect(REPRO_TABS[next].id)
        document.getElementById(`repro-tab-${REPRO_TABS[next].id}`)?.focus()
      }}>{tab.label}</button>)}
  </div>
}

export function ReproOverviewLink({ onClick }: { onClick: () => void }) {
  return <button type="button" className="repro-overview-link" onClick={onClick}>查看当前操作<ArrowRight size={16} aria-hidden="true" /></button>
}
