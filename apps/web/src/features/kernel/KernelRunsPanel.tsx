import { Play } from 'lucide-react'
import { useState } from 'react'

import {
  useCancelKernelRun,
  useKernelRuns,
  useStartKernelRun,
} from '@/api/kernel'

import { SubagentTimeline } from './SubagentTimeline'

export { foldSubagents } from './SubagentTimeline'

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
