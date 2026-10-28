import * as DialogPrimitive from '@radix-ui/react-dialog'
import { Bot, ChevronRight, CircleCheck, CircleStop, CircleX, Loader2, Maximize2, Terminal, X } from 'lucide-react'
import { useState } from 'react'

import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { type KernelRun, type KernelSubagentEvent, useKernelSubagents } from '@/api/kernel'

export interface ChildStep {
  tool: string
  brief: string
}

export interface ChildRow {
  child_id: string
  label: string
  mode: string
  steps: number
  stop: string | null
  cost: number | null
  prompt: number | null
  completion: number | null
  task: string
  calls: ChildStep[]
  summary: string
}

/** Folds start/progress/tool/end events into one row per child, in start order. */
export function foldSubagents(events: KernelSubagentEvent[]): ChildRow[] {
  const rows = new Map<string, ChildRow>()
  for (const e of events) {
    const row = rows.get(e.child_id) ?? {
      child_id: e.child_id, label: e.label ?? e.child_id.slice(0, 8), mode: e.mode ?? 'spawn',
      steps: 0, stop: null, cost: null, prompt: null, completion: null, task: '', calls: [], summary: '',
    }
    if (e.kind === 'start') {
      row.label = e.label ?? row.label
      row.mode = e.mode ?? row.mode
      if (typeof e.prompt === 'string') row.task = e.prompt
    }
    if (e.kind === 'progress' && e.step) row.steps = Math.max(row.steps, e.step)
    if (e.kind === 'tool' && e.tool) row.calls = [...row.calls, { tool: e.tool, brief: e.brief ?? '' }]
    if (e.kind === 'end') {
      row.stop = e.stop ?? 'final'
      row.steps = e.steps ?? row.steps
      row.cost = e.cost_usd ?? null
      row.prompt = typeof e.prompt === 'number' ? e.prompt : null
      row.completion = e.completion ?? null
      row.summary = e.summary ?? ''
    }
    rows.set(e.child_id, row)
  }
  return [...rows.values()]
}

const STOP_LABEL: Record<string, string> = { final: '完成', cancelled: '已取消', error: '出错' }

function stopLabel(stop: string | null) {
  if (stop === null) return '运行中'
  if (stop.startsWith('limit:')) return '达到上限'
  return STOP_LABEL[stop] ?? stop
}

function StopIcon({ stop }: { stop: string | null }) {
  if (stop === null) return <Loader2 className="size-4 animate-spin text-[var(--mo-accent,#1a73e8)]" aria-label="运行中" />
  if (stop === 'final') return <CircleCheck className="size-4 text-green-700" aria-label="完成" />
  if (stop === 'cancelled') return <CircleStop className="size-4 text-[var(--mo-ink-muted)]" aria-label="已取消" />
  return <CircleX className="size-4 text-red-700" aria-label={stopLabel(stop)} />
}

function meta(r: ChildRow) {
  const parts = [`${r.steps} 步`, `${r.calls.length} 次工具调用`]
  if (r.prompt !== null) parts.push(`${r.prompt + (r.completion ?? 0)} tokens`)
  if (r.cost !== null) parts.push(`$${r.cost.toFixed(4)}`)
  return parts.join(' · ')
}

function StepStream({ calls, live, limit }: { calls: ChildStep[]; live: boolean; limit?: number }) {
  const shown = limit ? calls.slice(-limit) : calls
  const hidden = calls.length - shown.length
  return (
    <ol className="mo-subagent-steps" data-testid="subagent-steps">
      {hidden > 0 ? <li className="mo-subagent-step mo-subagent-step--more">… 前面还有 {hidden} 步</li> : null}
      {shown.map((c, i) => (
        <li key={i} className="mo-subagent-step">
          <Terminal className="size-3.5 shrink-0" aria-hidden />
          <span className="mo-subagent-step-tool">{c.tool}</span>
          <code className="mo-subagent-step-brief">{c.brief}</code>
        </li>
      ))}
      {live ? (
        <li className="mo-subagent-step mo-subagent-step--live"><Loader2 className="size-3.5 animate-spin" aria-hidden /> 思考中…</li>
      ) : null}
      {calls.length === 0 && !live ? <li className="mo-subagent-step mo-subagent-step--more">没有调用工具</li> : null}
    </ol>
  )
}

function SubagentDetail({ row, onClose }: { row: ChildRow; onClose: () => void }) {
  return (
    <DialogPrimitive.Root open onOpenChange={(o) => (o ? null : onClose())}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="ui-overlay fixed inset-0 z-50" />
        <DialogPrimitive.Content
          className="ui-dialog fixed left-1/2 top-1/2 z-50 grid max-h-[85vh] w-[calc(100%-2rem)] max-w-2xl -translate-x-1/2 -translate-y-1/2 gap-3 overflow-y-auto overflow-x-hidden p-5 grid-cols-[minmax(0,1fr)]"
          data-testid="subagent-detail"
          aria-describedby={undefined}
        >
          <div className="flex items-center gap-2">
            <Bot className="size-5" aria-hidden />
            <DialogPrimitive.Title className="flex-1 text-base font-semibold text-[var(--mo-ink)]">{row.label}</DialogPrimitive.Title>
            <span className="flex items-center gap-1 text-sm"><StopIcon stop={row.stop} />{stopLabel(row.stop)}</span>
            <DialogPrimitive.Close className="m3-btn m3-btn--text" aria-label="关闭"><X className="size-4" /></DialogPrimitive.Close>
          </div>
          <p className="m3-settings-row-sub">
            {row.mode === 'fork' ? '分叉上下文' : '独立上下文'} · 只读 · {meta(row)}
          </p>
          <section>
            <h5 className="mo-subagent-h">任务</h5>
            <p className="whitespace-pre-wrap text-sm">{row.task || '（未记录）'}</p>
          </section>
          <section>
            <h5 className="mo-subagent-h">步骤</h5>
            <StepStream calls={row.calls} live={row.stop === null} />
          </section>
          <section>
            <h5 className="mo-subagent-h">结果</h5>
            {row.summary ? <SafeMarkdown markdown={row.summary} className="text-sm" /> : (
              <p className="text-sm">{row.stop === null ? '运行中…' : '（无文本结果）'}</p>
            )}
          </section>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}

/** Collapsed rows show plain prose: drop markdown headings, fences, rules and emphasis marks. */
export function plainSummary(md: string) {
  return md
    .replace(/```[\s\S]*?```/g, ' ')
    .split('\n')
    .map((l) => l.replace(/^\s{0,3}(#{1,6}\s+|[-*]\s+|>\s*|\|)/, '').replace(/[*_`]/g, '').trim())
    .filter((l) => l && !/^[-|:\s]+$/.test(l))
    .join(' ')
}

export function SubagentRow({ row, defaultOpen = false }: { row: ChildRow; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen)
  const [detail, setDetail] = useState(false)
  const live = row.stop === null
  return (
    <li className="mo-subagent" data-testid="subagent-row" data-state={open ? 'open' : 'closed'}>
      <div className="mo-subagent-head">
        <button
          type="button"
          className="mo-subagent-toggle"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          <ChevronRight className="mo-subagent-chevron size-4 shrink-0" aria-hidden />
          <StopIcon stop={row.stop} />
          <span className="mo-subagent-label">{row.label}</span>
          <span className="mo-subagent-meta">
            {live && row.calls.length ? `${row.calls[row.calls.length - 1].tool} ${row.calls[row.calls.length - 1].brief}` : meta(row)}
          </span>
        </button>
        <span className="mo-subagent-status">{stopLabel(row.stop)}</span>
        <button type="button" className="m3-btn m3-btn--text mo-subagent-open" onClick={() => setDetail(true)} aria-label={`查看 ${row.label} 详情`}>
          <Maximize2 className="size-4" aria-hidden />
        </button>
      </div>
      {open ? (
        <div className="mo-subagent-body">
          <StepStream calls={row.calls} live={live} limit={6} />
          {row.summary ? <p className="mo-subagent-summary" data-testid="subagent-summary">{plainSummary(row.summary)}</p> : null}
        </div>
      ) : null}
      {detail ? <SubagentDetail row={row} onClose={() => setDetail(false)} /> : null}
    </li>
  )
}

export function SubagentList({ rows, running }: { rows: ChildRow[]; running: boolean }) {
  const done = rows.filter((r) => r.stop !== null).length
  return (
    <div data-testid="subagent-timeline" className="mo-subagents">
      <div className="mo-subagents-title">
        <Bot className="size-4" aria-hidden />
        {rows.length === 0
          ? running ? '尚未派生子智能体…' : '本次运行没有派生子智能体'
          : `子智能体 ${done}/${rows.length} 完成`}
      </div>
      {rows.length ? <ul className="mo-subagent-list">{rows.map((r) => <SubagentRow key={r.child_id} row={r} />)}</ul> : null}
    </div>
  )
}

export function SubagentTimeline({ run }: { run: KernelRun }) {
  const query = useKernelSubagents(run.session_id, run.status === 'running')
  return <SubagentList rows={foldSubagents(query.data ?? [])} running={run.status === 'running'} />
}
