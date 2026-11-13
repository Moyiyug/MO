import type { ReproQuestion, ReproRun, ReproStep, ReproTimelineItem } from '@/api/repro'

export const STAGES = ['intake', 'plan', 'probe', 'setup', 'smoke', 'experiment', 'compare', 'report'] as const
export const STAGE_ZH: Record<string, string> = {
  intake: '接收', plan: '读仓库定计划', probe: '探测环境', setup: '装环境', smoke: '冒烟测试',
  experiment: '跑实验', compare: '对照结果', report: '出报告',
}
export const STATUS_ZH: Record<string, string> = {
  pending: '排队中', preparing: '准备中', running: '运行中', needs_user: '等你回答', blocked: '受阻',
  done: '已完成', failed: '失败', cancelled: '已取消', stale: '历史记录',
  awaiting_approval: '等待审阅计划', approved: '已批准，待执行', interrupted: '运行已中断',
}
export const VERDICT_ZH: Record<string, string> = {
  reproduced: '已复现', partially_reproduced: '部分复现', not_reproduced: '未复现', blocked: '受阻', diagnosed: '已诊断',
}
export const CATEGORY_ZH: Record<string, string> = {
  timeout: '超时', permission_denied: '权限不足', no_gpu: '没有 GPU', cuda_driver_mismatch: 'CUDA/驱动不匹配',
  oom: '内存/显存不足', python_version: 'Python 版本不符', dep_conflict: '依赖冲突', missing_pkg: '缺少依赖包',
  toolchain_missing: '缺编译工具链', auth_required: '需要登录凭据', missing_weights: '缺少权重', missing_data: '缺少数据',
  network: '网络问题', path_encoding: '路径/编码问题', readme_outdated: 'README 过时', unknown: '未知错误',
}
export const REPRO_ACTION_ERROR: Record<string, string> = {
  EXPERIMENT_DESIGN_BLOCKED: '实验条件有冲突。请修订设计后生成新计划。',
  EXPERIMENT_DESIGN_NEEDS_INFORMATION: '还有影响实验执行的条件待确认。请核对数据、比较口径和来源。',
  APPROVED_ENV_CHANGED: '已批准环境的指纹发生变化。请重新生成计划并批准。',
  ENV_CHANGED: '已批准环境的指纹发生变化。请重新生成计划并批准。',
  HOST_PYTHON_REPROBE_REQUIRED: '旧记录缺少基础解释器指纹。请重新探测后生成恢复计划。',
  SOURCE_CHANGED: '源快照已变化。请重新预览、导入来源并生成计划。',
  SOURCE_DESTINATION_EXISTS: '工作区已占用。请生成恢复计划以使用独立工作区。',
  RUN_BUSY: '工作区正在使用或运行状态已变化。请等待运行停止，再刷新计划。',
  WORKSPACE_ENV_UNAVAILABLE: '现有工作区环境无法安全复用。请生成恢复计划或核对工作区设置。',
  WORKSPACE_ENV_INCOMPATIBLE: '工作区解释器不满足当前版本约束。请核对环境或调整计划。',
}
export const TOOL_ZH: Record<string, string> = {
  repro_stage: '进入阶段', load_skill: '加载技能', env_probe: '探测环境', repo_plan: '分析仓库', dep_resolve: '解析依赖',
  classify_error: '诊断错误', run_and_verify: '执行并验证', fetch_asset: '下载资源', paper_numbers: '提取论文数值',
  compare_results: '对照结果', repro_report: '生成报告', ask_user: '向你提问', fix_log: '记录修复',
  bash: '执行命令', pwsh: '执行命令', read: '读取文件', write: '写入文件', edit: '修改文件', grep: '搜索内容', glob: '列出文件',
}

export type StageState = 'done' | 'failed' | 'warn' | 'active' | 'todo' | 'skipped'
export const logLineId = (step: string, stream: string, line: number) => `repro-step-${step}-${stream}-line-${line}`

const COMMAND_STAGES: string[] = ['setup', 'smoke', 'experiment']

/** A stage whose steps all failed (none verified) is not "done", however the run moved on
 * (Windows 11 run: 装环境 showed a green check over 28 failed `create venv` steps). */
export function stageFailed(steps: ReproStep[] = []): boolean {
  const finished = steps.filter((s) => s.status !== 'running')
  return finished.length > 0 && !finished.some((s) => s.status === 'verified')
}

const GOOD_VERDICTS = ['reproduced', 'partially_reproduced', 'diagnosed']

export function stageStates(
  run: Pick<ReproRun, 'stage' | 'visited' | 'status' | 'mode'> & { steps?: ReproStep[]; verdict?: string | null },
): Record<string, StageState> {
  const byStage = stepsByStage(run.steps)
  const raw = stageStatesRaw(run)
  // A run that ended blocked / not reproduced did not "finish" the stage it stopped in, and a
  // run where every command failed did not get past anything (Windows retest: 探测环境 green
  // while all commands failed in the sandbox).
  const finished = ['done', 'failed', 'cancelled', 'stale', 'interrupted'].includes(run.status)
  const badEnd = finished && (run.status === 'failed' || (!!run.verdict && !GOOD_VERDICTS.includes(run.verdict)))
  const all = (run.steps ?? []).filter((x) => x.status !== 'running')
  const nothingRan = all.length > 0 && !all.some((x) => x.status === 'verified')
  for (const s of STAGES) {
    if (raw[s] !== 'done') continue
    const mine = byStage[s] ?? []
    const verified = mine.some((x) => x.status === 'verified')
    if (stageFailed(mine)) raw[s] = 'failed'
    // Command stages count as done only with a verified step; visited without one is a warning.
    else if (COMMAND_STAGES.includes(s) && !verified) raw[s] = 'warn'
    else if (s === run.stage && s !== 'report' && badEnd && !verified && (nothingRan || mine.length === 0)) raw[s] = 'warn'
  }
  return raw
}

function stageStatesRaw(run: Pick<ReproRun, 'stage' | 'visited' | 'status' | 'mode'>): Record<string, StageState> {
  const visited = new Set(run.visited ?? [])
  const cur = STAGES.indexOf(run.stage as (typeof STAGES)[number])
  const finished = ['done', 'failed', 'cancelled', 'stale', 'interrupted'].includes(run.status)
  const out: Record<string, StageState> = {}
  STAGES.forEach((s, i) => {
    if (s === run.stage) out[s] = finished ? 'done' : 'active'
    else if (visited.has(s) || i < cur) out[s] = visited.has(s) ? 'done' : 'skipped'
    else out[s] = 'todo'
  })
  return out
}

export function stepsByStage(steps: ReproStep[] = []): Record<string, ReproStep[]> {
  const out: Record<string, ReproStep[]> = {}
  for (const s of steps) (out[s.stage] ??= []).push(s)
  return out
}

export function commandSummary(command: string, argv?: string[] | null): string {
  if (!argv?.length) return command.trim().replace(/\s+/g, ' ')
  const [program, ...args] = argv
  return [program.split(/[\\/]/).at(-1), ...args].map((part) => /\s/.test(part ?? '') ? JSON.stringify(part) : part).join(' ')
}

export function roundTime(run: Pick<ReproRun, 'active_s' | 'observed_at' | 'timer_running'>, now: number, receivedAt?: number) {
  const base = run.active_s ?? 0
  const snapshot = Date.parse(run.observed_at ?? '')
  if (!run.timer_running || !Number.isFinite(snapshot)) return { seconds: base, stale: false }
  const elapsed = Math.max(0, (now - (receivedAt ?? snapshot)) / 1000)
  return { seconds: base + Math.min(5, elapsed), stale: elapsed >= 5 }
}

/** First meaningful error line of a failed step: shown under the step instead of just a red X. */
export function stepError(step: ReproStep): string {
  if (step.status !== 'failed') return ''
  const lines = (step.tail ?? '').split('\n').map((l) => l.trim()).filter(Boolean)
  const hit = lines.find((l) => /error|denied|拒绝|失败|not found|cannot|can't|failed|exception|traceback/i.test(l))
  const code = step.outcome && step.outcome !== 'failed' ? step.outcome : step.exit_code != null ? `exit ${step.exit_code}` : ''
  const line = hit ?? lines[lines.length - 1] ?? code
  return line.length > 160 ? line.slice(0, 157) + '…' : line
}

/** Collapse consecutive steps with the same command and the same outcome/error into one row with a count. */
export type StepGroup = { step: ReproStep; steps: ReproStep[]; count: number; error: string }
export function collapseSteps(steps: ReproStep[] = []): StepGroup[] {
  const out: StepGroup[] = []
  for (const st of steps) {
    const error = stepError(st)
    const last = out[out.length - 1]
    if (last && last.step.command.trim() === st.command.trim() && last.step.stage === st.stage && last.step.cwd === st.cwd
      && JSON.stringify(last.step.argv) === JSON.stringify(st.argv) && last.step.status === st.status && last.error === error) {
      last.count += 1
      last.step = st
      last.steps.push(st)
    } else out.push({ step: st, steps: [st], count: 1, error })
  }
  return out
}

/** Chat-like grouping: visible assistant text stays open; reasoning + tool calls + results fold into one process block. */
export type LogBlock =
  | { kind: 'stage'; item: Extract<ReproTimelineItem, { type: 'stage' }> }
  | { kind: 'note'; item: Extract<ReproTimelineItem, { type: 'note' }> }
  | { kind: 'text'; text: string; ts: number }
  | { kind: 'process'; reasoning: string[]; calls: { id: string; name: string; args: string; result?: string }[]; approvals: string[]; ts: number }

export function buildLog(timeline: ReproTimelineItem[] = []): LogBlock[] {
  const blocks: LogBlock[] = []
  let proc: Extract<LogBlock, { kind: 'process' }> | null = null
  const byId = new Map<string, { id: string; name: string; args: string; result?: string }>()
  const flush = () => {
    if (proc && (proc.calls.length || proc.reasoning.length)) blocks.push(proc)
    proc = null
  }
  const ensure = (ts: number) => (proc ??= { kind: 'process', reasoning: [], calls: [], approvals: [], ts })
  for (const it of timeline) {
    if (it.type === 'stage' || it.type === 'note') {
      flush()
      blocks.push(it.type === 'stage' ? { kind: 'stage', item: it } : { kind: 'note', item: it })
    } else if (it.type === 'assistant') {
      const p = ensure(it.ts)
      if (it.reasoning) p.reasoning.push(it.reasoning)
      if (it.text && !it.tool_calls?.length) {
        flush()
        blocks.push({ kind: 'text', text: it.text, ts: it.ts })
        continue
      }
      if (it.text) p.reasoning.push(it.text)
      for (const c of it.tool_calls ?? []) {
        const call = { id: c.id, name: c.name, args: c.args }
        byId.set(c.id, call)
        p.calls.push(call)
      }
    } else if (it.type === 'tool') {
      const call = byId.get(it.call_id)
      if (call) call.result = it.result
    } else if (it.type === 'approval') {
      ensure(it.ts).approvals.push(it.reason)
    }
  }
  flush()
  return blocks
}

export function fmtDuration(s?: number | null): string {
  if (!s && s !== 0) return '—'
  if (s < 60) return `${Math.round(s)} 秒`
  return `${Math.floor(s / 60)} 分 ${Math.round(s % 60)} 秒`
}

export function argSummary(name: string, args: string): string {
  try {
    const a = JSON.parse(args) as Record<string, unknown>
    const detail = a.description ?? a.purpose
    const d = typeof detail === 'string' ? detail.trim() : ''
    if (d) return d.length > 120 ? `${d.slice(0, 120)}…` : d
    const v = a.cmd ?? a.command ?? a.stage ?? a.name ?? a.path ?? a.url ?? a.pattern ?? a.change
    if (typeof v === 'string') return v.length > 120 ? `${v.slice(0, 120)}…` : v
    if (Array.isArray(a.argv) && a.argv.every((arg): arg is string => typeof arg === 'string')) {
      const summary = commandSummary('', a.argv)
      return summary.length > 120 ? `${summary.slice(0, 120)}…` : summary
    }
    if (name === 'ask_user' && Array.isArray(a.cards)) return `${a.cards.length} 个问题`
  } catch { /* partial json */ }
  return ''
}

export function initialAnswer(q: ReproQuestion): string {
  if (q.kind === 'scale') return ''
  if (q.default != null) return String(q.default)
  if (q.kind === 'choice' && q.options[0]) return q.options[0].value
  if (q.kind === 'confirm') return 'yes'
  return ''
}

/** dsh-style call outcome for the one-line tool row: running until a result arrives; failed when the result carries a kernel error code or a non-zero exit. */
export function callOutcome(result?: string): 'running' | 'ok' | 'failed' {
  if (result === undefined) return 'running'
  try {
    const value = JSON.parse(result) as Record<string, unknown>
    if (value.error || value.ok === false) return 'failed'
    if (typeof value.verified === 'boolean') return value.verified ? 'ok' : 'failed'
    if (value.outcome && value.outcome !== 'ok') return 'failed'
  } catch { /* truncated or plain text: inspect the available prefix */ }
  const head = result.slice(0, 400)
  if (/"verified"\s*:\s*false/.test(head)) return 'failed'
  if (/"verified"\s*:\s*true/.test(head)) return 'ok'
  if (/^\s*(error|错误)\b|INFRA_BROKEN|REPEATED_(FAILING_)?CALL|"ok"\s*:\s*false|exit(_code| code)?["\s:=]+[1-9]/i.test(head)) return 'failed'
  return 'ok'
}

/** "执行命令 ×3 · 读文件" — tool mix for a folded process block. */
export function toolMix(calls: { name: string }[]): { name: string; count: number }[] {
  const m = new Map<string, number>()
  for (const c of calls) m.set(c.name, (m.get(c.name) ?? 0) + 1)
  return [...m].map(([name, count]) => ({ name, count }))
}

/** dsh-style first error line for a failed call row: the kernel error message, else the first non-empty stderr line. */
export function callError(result?: string): string {
  if (!result) return ''
  const clip = (t: string) => { const l = t.split(/\r?\n/).map((x) => x.trim()).find(Boolean) ?? ''; return l.length > 160 ? `${l.slice(0, 160)}…` : l }
  try {
    const o = JSON.parse(result) as Record<string, unknown>
    const e = o.error as { code?: string; message?: string } | undefined
    if (e && (e.message || e.code)) return clip([e.code, e.message].filter(Boolean).join(': '))
    if (typeof o.stderr_tail === 'string' && o.stderr_tail.trim()) return clip(o.stderr_tail)
    if (o.verified === false && o.checks && typeof o.checks === 'object') {
      const failed = Object.entries(o.checks).filter(([, passed]) => !passed).map(([name]) => name)
      if (failed.length) return clip(`未通过验收：${failed.join('、')}`)
    }
    if (typeof o.stderr === 'string' && o.stderr.trim()) return clip(o.stderr)
    if (typeof o.detail === 'string' && o.detail.trim()) return clip(o.detail)
  } catch { /* plain text result */ }
  const m = /(?:^|\n)\s*(?:error|错误)[^\n]*/i.exec(result)
  return m ? clip(m[0]) : ''
}

export const OUTCOME_ZH: Record<'running' | 'ok' | 'failed', string> = { running: '运行中', ok: '已完成', failed: '失败' }
