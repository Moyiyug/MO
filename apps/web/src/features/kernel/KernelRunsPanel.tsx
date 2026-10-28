import { Bot, CircleCheck, CircleStop, CircleX, Loader2, Play } from 'lucide-react'
import { useState } from 'react'

import {
  type KernelRun,
  type KernelSubagentEvent,
  useCancelKernelRun,
  useKernelRuns,
  useKernelSubagents,
  useStartKernelRun,
} from '@/api/kernel'

interface ChildRow {
  child_id: string
  label: string
  mode: string
  steps: number
  stop: string | null
  cost: number | null
  prompt: number | null
  completion: number | null
}

/** Folds start/progress/end events into one row per child, in start order. */
export function foldSubagents(events: KernelSubagentEvent[]): ChildRow[] {
  const rows = new Map<string, ChildRow>()
  for (const e of events) {
    const row = rows.get(e.child_id) ?? {
      child_id: e.child_id, label: e.label ?? e.child_id.slice(0, 8), mode: e.mode ?? 'spawn',
      steps: 0, stop: null, cost: null, prompt: null, completion: null,
    }
    if (e.kind === 'progress' && e.step) row.steps = Math.max(row.steps, e.step)
    if (e.kind === 'end') {
      row.stop = e.stop ?? 'final'
      row.steps = e.steps ?? row.steps
      row.cost = e.cost_usd ?? null
      row.prompt = e.prompt ?? null
      row.completion = e.completion ?? null
    }
    rows.set(e.child_id, row)
  }
  return [...rows.values()]
}

const STOP_LABEL: Record<string, string> = {
  final: '完成', cancelled: '已取消', error: '出错',
}

function StopIcon({ stop }: { stop: string | null }) {
  if (stop === null) return <Loader2 className="size-4 animate-spin" aria-label="运行中" />
  if (stop === 'final') return <CircleCheck className="size-4 text-green-700" aria-label="完成" />
  if (stop === 'cancelled') return <CircleStop className="size-4" aria-label="已取消" />
  return <CircleX className="size-4 text-red-700" aria-label={stop} />
}

export function SubagentTimeline({ run }: { run: KernelRun }) {
  const query = useKernelSubagents(run.session_id, run.status === 'running')
  const rows = foldSubagents(query.data ?? [])
  return (
    <div data-testid="subagent-timeline" className="mt-3">
      <h4 className="m3-settings-row-title">子智能体时间线（{rows.length}）</h4>
      {rows.length === 0 ? (
        <p className="m3-settings-row-sub">{run.status === 'running' ? '尚未派生子智能体…' : '本次运行没有派生子智能体。'}</p>
      ) : (
        <ol className="mt-2 grid gap-2">
          {rows.map((r) => (
            <li key={r.child_id} className="m3-card flex items-center gap-3 p-3" data-testid="subagent-row">
              <Bot className="size-4 shrink-0" aria-hidden />
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium">{r.label}</div>
                <div className="m3-settings-row-sub">
                  {r.mode === 'fork' ? '分叉上下文' : '独立上下文'} · 只读 · 第 {r.steps} 步
                  {r.prompt !== null ? ` · 输入 ${r.prompt} / 输出 ${r.completion} tokens` : ''}
                  {r.cost !== null ? ` · $${r.cost.toFixed(4)}` : ''}
                </div>
              </div>
              <span className="flex items-center gap-1 text-sm">
                <StopIcon stop={r.stop} />
                {r.stop === null ? '运行中' : STOP_LABEL[r.stop] ?? r.stop}
              </span>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

const RUN_LABEL: Record<string, string> = { running: '运行中', done: '已完成', cancelled: '已取消', error: '出错' }

export function KernelRunsPanel() {
  const runs = useKernelRuns()
  const start = useStartKernelRun()
  const cancel = useCancelKernelRun()
  const [workspace, setWorkspace] = useState('')
  const [prompt, setPrompt] = useState('')
  const data = runs.data
  if (!data) return null
  const ws = workspace || data.workspaces[0] || ''
  return (
    <div className="m3-card m3-settings-card mt-4" data-testid="kernel-runs">
      <div className="m3-settings-row m3-settings-row--top">
        <div className="min-w-0 flex-1">
          <h3 className="m3-settings-row-title">仓库研究（内核实跑）</h3>
          <p className="m3-settings-row-sub">
            在沙箱里只读研究一个工作区；独立问题会派给并行的只读子智能体。写文件或访问白名单外网络会弹窗请你确认。
          </p>
          {!data.workspace_root_configured ? (
            <p className="m3-settings-row-sub">服务端未配置 MO_KERNEL_WORKSPACE_ROOT，无法发起运行。</p>
          ) : (
            <form
              className="mt-3 grid gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                if (ws && prompt.trim()) start.mutate({ workspace: ws, prompt })
              }}
            >
              <label className="m3-field">
                <span>工作区</span>
                <select value={ws} onChange={(e) => setWorkspace(e.target.value)} aria-label="工作区">
                  {data.workspaces.map((w) => <option key={w} value={w}>{w}</option>)}
                </select>
              </label>
              <label className="m3-field">
                <span>研究问题</span>
                <textarea rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)} aria-label="研究问题" />
              </label>
              <div>
                <button type="submit" className="m3-btn m3-btn--filled" disabled={!ws || !prompt.trim() || start.isPending}>
                  <Play className="size-4" aria-hidden /> 开始运行
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
      {data.items.map((run) => (
        <div key={run.session_id} className="m3-settings-row m3-settings-row--top" data-testid="kernel-run">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className="m3-badge">{RUN_LABEL[run.status] ?? run.status}</span>
              <span className="truncate font-medium">{run.workspace}：{run.prompt}</span>
              {run.status === 'running' ? (
                <button type="button" className="m3-btn m3-btn--text" onClick={() => cancel.mutate(run.session_id)}>
                  取消
                </button>
              ) : null}
            </div>
            <p className="m3-settings-row-sub">
              {run.steps} 步 · 输入 {run.prompt_tokens}（缓存命中 {run.cache_hit_tokens}）· 输出 {run.completion_tokens} · $
              {run.cost_usd.toFixed(4)}
            </p>
            {run.text ? <p className="mt-2 whitespace-pre-wrap text-sm">{run.text}</p> : null}
            <SubagentTimeline run={run} />
          </div>
        </div>
      ))}
    </div>
  )
}
