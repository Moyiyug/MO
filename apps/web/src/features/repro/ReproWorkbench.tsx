import {
  AlertTriangle, Check, ChevronRight, CircleDashed, Clock, FileText, Loader2, Square, Stethoscope, TerminalSquare, Wrench, X,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useAnswerKernelApproval, useKernelApprovals } from '@/api/kernel'
import {
  ACTIVE, reproBundleUrl, reproLogUrl, type ReproRun, type ReproStep, useAnswerRepro, useCancelRepro, useContinueRepro, useReproRun,
} from '@/api/repro'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { routePaths } from '@/app/routePaths'
import { KernelApprovalCard } from '@/features/kernel/KernelApprovalDialog'
import { useInlineApprovalSession } from '@/features/kernel/inlineApprovals'

import { QuestionForm } from './QuestionCard'
import { ReproPlanPanel } from './ReproPlanPanel'
import {
  argSummary, buildLog, callError, callOutcome, OUTCOME_ZH, CATEGORY_ZH, collapseSteps, fmtDuration, STAGE_ZH, STAGES, stageStates, STATUS_ZH, stepsByStage, TOOL_ZH, toolMix, VERDICT_ZH,
} from './reproView'

function statusBadge(status: string) {
  const cls = status === 'done' ? 'ok' : ['needs_user', 'awaiting_approval', 'approved'].includes(status) ? 'wait' : ACTIVE.includes(status as never) ? 'run' : status === 'failed' || status === 'blocked' ? 'bad' : 'draft'
  return <span className={`m3-badge m3-badge--${cls}`} data-testid="repro-status">{STATUS_ZH[status] ?? status}</span>
}

function StepIcon({ step }: { step: ReproStep }) {
  if (step.status === 'running') return <Loader2 className="repro-spin" aria-label="运行中" />
  if (step.status === 'verified') return <Check aria-label="已验证" />
  return <X aria-label="失败" />
}

function Timeline({ run }: { run: ReproRun }) {
  const states = stageStates(run)
  const steps = stepsByStage(run.steps)
  return (
    <nav className="repro-timeline" aria-label="复现步骤">
      <ol>
        {STAGES.filter((s) => run.mode !== 'diagnose' || ['intake', 'plan', 'probe', 'report'].includes(s)).map((s) => (
          <li key={s} className="repro-tl-stage" data-state={states[s]} data-testid={`repro-stage-${s}`}>
            <div className="repro-tl-head">
              <span className="repro-tl-dot" aria-hidden>
                {states[s] === 'done' ? <Check /> : states[s] === 'failed' ? <X aria-label="失败" /> : states[s] === 'warn' ? <AlertTriangle aria-label="未验证" /> : states[s] === 'active' && ACTIVE.includes(run.status) ? <Loader2 className="repro-spin" /> : <CircleDashed />}
              </span>
              <span className="repro-tl-name">{STAGE_ZH[s]}</span>
              {steps[s]?.length ? <span className="repro-tl-count">{steps[s].length}</span> : null}
            </div>
            {steps[s]?.length ? (
              <ul className="repro-tl-steps">
                {collapseSteps(steps[s]).map(({ step: st, count, error }) => (
                  <li key={st.id} id={`repro-step-${st.id}`} data-status={st.status} title={st.command}>
                    <StepIcon step={st} />
                    <div className="repro-step-detail">
                      <span className="repro-step-purpose">{st.purpose || st.command}</span>
                      {count > 1 ? <span className="repro-tl-repeat" data-testid="repro-step-repeat"> ×{count}</span> : null}
                      {error ? <span className="repro-tl-err" data-testid="repro-step-error">{error}</span> : null}
                      {st.status !== 'running' ? <span className="block text-xs text-m3-on-surface-variant">
                        {st.exit_code == null ? '未执行完成' : `程序退出 ${st.exit_code}`} · {st.verified ? '验证通过' : '验证未通过'}
                      </span> : null}
                      {st.observations?.map((obs) => (
                        <details key={obs.id} className="repro-muted">
                          <summary>{obs.metric} = {obs.value}{obs.unit === 'percent' ? '%' : ''} · 日志第 {obs.line} 行</summary>
                          <pre className="repro-term repro-term--sm">{obs.text}</pre>
                          {!run.unavailable_evidence?.includes(st.id) ? <a href={reproLogUrl(run.id, st.id)} target="_blank" rel="noreferrer">打开完整输出</a> : <p>此日志文件已不可用。</p>}
                        </details>
                      ))}
                    </div>
                  </li>
                ))}
              </ul>
            ) : null}
          </li>
        ))}
      </ol>
    </nav>
  )
}

function ToolCall({ call }: { call: { id: string; name: string; args: string; result?: string } }) {
  const isCmd = call.name === 'run_and_verify' || call.name === 'bash' || call.name === 'pwsh'
  const summary = argSummary(call.name, call.args)
  const outcome = callOutcome(call.result)
  const err = outcome === 'failed' ? callError(call.result) : ''
  return (
    <details className="repro-call" data-tool={call.name} data-outcome={outcome}>
      <summary>
        {isCmd ? <TerminalSquare aria-hidden /> : <Wrench aria-hidden />}
        <span className="repro-call-name">{TOOL_ZH[call.name] ?? call.name}</span>
        {summary ? <code className="repro-call-arg">{summary}</code> : null}
        {err ? <span className="repro-call-err" title={err}>{err}</span> : null}
        <span className="mo-sr-only">{OUTCOME_ZH[outcome]}</span>
        <span className="repro-call-state" aria-hidden>
          {outcome === 'running' ? <Loader2 className="repro-spin" /> : outcome === 'failed' ? <X /> : <Check />}
        </span>
      </summary>
      <pre className="repro-term">{call.result ?? '…'}</pre>
    </details>
  )
}

function LogPane({ run }: { run: ReproRun }) {
  const blocks = useMemo(() => buildLog(run.timeline), [run.timeline])
  const ref = useRef<HTMLDivElement>(null)
  const last = blocks.length
  useEffect(() => {
    const el = ref.current?.parentElement
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 240) el.scrollTop = el.scrollHeight
  }, [last])
  return (
    <div className="repro-log" ref={ref} data-testid="repro-log" aria-live="polite">
      {blocks.length === 0 ? <p className="repro-empty">{ACTIVE.includes(run.status) ? '正在准备会话…' : '尚无执行日志。'}</p> : null}
      {blocks.map((b, i) => {
        if (b.kind === 'stage') return (
          <div key={i} className="repro-log-stage"><ChevronRight aria-hidden />进入「{b.item.stage_zh}」{b.item.note ? <span>· {b.item.note}</span> : null}</div>
        )
        if (b.kind === 'note') return <div key={i} className="repro-log-note">{b.item.text}</div>
        if (b.kind === 'text') return (
          <SafeMarkdown key={i} className="repro-log-text mo-markdown" markdown={b.text} />
        )
        const open = i === blocks.length - 1 && ACTIVE.includes(run.status)
        return (
          <details key={i} className="repro-proc" open={open || undefined}>
            <summary>
              <span className="repro-proc-title">{open ? '正在处理' : '已处理'} · {b.calls.length} 次工具调用{b.reasoning.length ? ' · 含思考' : ''}</span>
              <span className="repro-proc-mix" aria-hidden>
                {toolMix(b.calls).map((m) => <span key={m.name} className="repro-mix-chip">{TOOL_ZH[m.name] ?? m.name}{m.count > 1 ? ` ×${m.count}` : ''}</span>)}
                {b.calls.some((c) => callOutcome(c.result) === 'failed') ? <span className="repro-mix-chip repro-mix-chip--bad">{b.calls.filter((c) => callOutcome(c.result) === 'failed').length} 失败</span> : null}
              </span>
            </summary>
            <div className="repro-proc-body">
              {b.reasoning.map((r, j) => <p key={j} className="repro-think">{r}</p>)}
              {b.calls.map((c) => <ToolCall key={c.id} call={c} />)}
            </div>
          </details>
        )
      })}
      {ACTIVE.includes(run.status) ? <LiveLine run={run} /> : null}
      {run.report_md ? (
        <section className="repro-report mo-markdown" data-testid="repro-report">
          <h2><FileText aria-hidden />复现报告</h2>
          <SafeMarkdown markdown={run.report_md} />
        </section>
      ) : null}
    </div>
  )
}

function LiveLine({ run }: { run: ReproRun }) {
  const cur = [...(run.steps ?? [])].reverse().find((st) => st.status === 'running')
  return (
    <div className="repro-live" data-testid="repro-live" role="status">
      <Loader2 className="repro-spin" aria-hidden />
      <strong>{run.stage_zh ?? STAGE_ZH[run.stage]}</strong>
      {cur ? <code className="repro-call-arg">{cur.purpose || cur.command}</code> : <span className="repro-muted">思考中…</span>}
      <span className="repro-muted ml-auto">{fmtDuration(run.active_s)}</span>
    </div>
  )
}

function SidePane({ run }: { run: ReproRun }) {
  const answer = useAnswerRepro()
  const approvals = useKernelApprovals(true)
  const decide = useAnswerKernelApproval()
  const mine = (approvals.data ?? []).filter((a) => a.session_id === run.session_id)
  const diag = [...(run.diagnoses ?? [])].filter((d) => !(d.category === 'unknown' && d.confidence < 0.3)).reverse().slice(0, 4)
  const env = run.env as { os?: { name?: string; system?: string }; gpu_summary?: string; python?: { version: string }[]; disk_free_gb?: number; memory_gb?: number } | undefined
  return (
    <aside className="repro-side" aria-label="诊断与交互">
      {mine.map((a) => (
        <section key={a.id} className="repro-panel repro-panel--warn" data-testid="repro-approval">
          <h3>需要你的许可</h3>
          <KernelApprovalCard approval={a} busy={decide.isPending} onAnswer={(outcome) => decide.mutate({ id: a.id, outcome })} />
        </section>
      ))}
      {!run.readonly && run.pending_questions.length ? (
        <section className="repro-panel repro-panel--ask">
          <h3>Agent 想问你（第 {run.question_rounds} 轮）</h3>
          <QuestionForm
            key={run.pending_questions.map((q) => q.id).join()}
            questions={run.pending_questions}
            busy={answer.isPending}
            onSubmit={(answers) => answer.mutate({ id: run.id, input: answers })}
          />
          {answer.error ? <p className="repro-err">{String(answer.error)}</p> : null}
        </section>
      ) : null}
      {run.verdict ? (
        <section className="repro-panel" data-testid="repro-verdict" data-verdict={run.verdict}>
          <h3>结论</h3>
          <p className="repro-verdict">{run.verification?.target_verified
            ? run.verification.kind === 'test_suite' ? '目标测试已验证' : '示例已验证'
            : run.verdict_zh ?? VERDICT_ZH[run.verdict]}</p>
          <p className="repro-muted">{run.verification_target
            ? `验收范围：${run.verification_target.description}。结论仅适用于此目标。`
            : '尚未固定验收目标，本次只记录局部验证。'}</p>
          {run.verification?.reason ? <p className="repro-muted">{run.verification.reason}</p> : null}
          {run.summary ? <p className="repro-muted repro-clamp" title="完整内容见中间的复现报告">{run.summary}</p> : null}
          {run.comparison?.rows.length ? (
            <table className="repro-cmp">
              <thead><tr><th>指标</th><th>参考值</th><th>实测值</th><th /></tr></thead>
              <tbody>
                {run.comparison.rows.map((r) => (
                  <tr key={r.metric}><td>{r.metric}</td><td>{r.paper ?? '—'}</td>
                    <td>{r.evidence && r.ours != null
                      ? <a href={`#repro-step-${r.evidence.step_id}`} title={`查看日志第 ${r.evidence.line} 行`}>{r.ours}{r.unit === 'percent' ? '%' : ''}</a>
                      : '—'}</td><td>{r.within_tol == null ? '' : r.within_tol ? '✓' : '✗'}</td></tr>
                ))}
              </tbody>
            </table>
          ) : null}
        </section>
      ) : null}
      {diag.length ? (
        <section className="repro-panel">
          <h3><Stethoscope aria-hidden />诊断</h3>
          {diag.map((d, i) => (
            <div key={i} className="repro-diag" data-testid="repro-diagnosis">
              <div className="repro-diag-head">
                <AlertTriangle aria-hidden />
                <strong>{CATEGORY_ZH[d.category] ?? d.category}</strong>
                <span className="repro-muted">置信度 {Math.round(d.confidence * 100)}%</span>
              </div>
              {d.evidence_lines[0] ? <pre className="repro-term repro-term--sm">{d.evidence_lines.slice(0, 3).join('\n')}</pre> : null}
              {d.suggested_fixes[0] ? <p className="repro-muted">建议：{d.suggested_fixes[0].action}</p> : null}
            </div>
          ))}
        </section>
      ) : null}
      {run.fixes?.length ? (
        <section className="repro-panel">
          <h3><Wrench aria-hidden />修复记录</h3>
          <ul className="repro-fixes">
            {run.fixes.map((f) => <li key={f.id}><span className="m3-badge m3-badge--draft">{f.kind}</span> {f.change}</li>)}
          </ul>
        </section>
      ) : null}
      {env?.os ? (
        <section className="repro-panel">
          <h3>环境</h3>
          <dl className="repro-env">
            <dt>系统</dt><dd>{env.os.system ?? env.os.name}</dd>
            <dt>GPU</dt><dd>{env.gpu_summary ?? '无'}</dd>
            <dt>Python</dt><dd>{(env.python ?? []).map((p) => p.version).slice(0, 3).join(' / ') || '—'}</dd>
            {env.memory_gb ? <><dt>内存</dt><dd>{env.memory_gb} GB</dd></> : null}
            {env.disk_free_gb ? <><dt>磁盘剩余</dt><dd>{env.disk_free_gb} GB</dd></> : null}
          </dl>
        </section>
      ) : null}
    </aside>
  )
}

export function ReproWorkbench({ runId }: { runId: string }) {
  const navigate = useNavigate()
  const q = useReproRun(runId)
  const run = q.data
  useInlineApprovalSession(run?.session_id)
  const cont = useContinueRepro()
  const cancel = useCancelRepro()
  const [text, setText] = useState('')
  if (q.isLoading) return <div className="repro-empty p-8">加载中…</div>
  if (!run) return <div className="repro-empty p-8">找不到这次复现：{String(q.error ?? '')}</div>
  const running = ACTIVE.includes(run.status)
  const canContinue = !running && !run.readonly && !run.pending_questions.length && !['awaiting_approval', 'approved', 'interrupted'].includes(run.status)
  return (
    <div className="repro-wb" data-testid="repro-workbench" data-status={run.status}>
      <header className="repro-wb-bar">
        <div className="min-w-0">
          <h1 className="repro-title" title={run.repo_url}>{run.title}</h1>
          <p className="repro-muted truncate">{run.repo_url}{run.paper_ref ? ` · ${run.paper_ref}` : ''}</p>
        </div>
        <div className="repro-wb-meta">
          {statusBadge(run.status)}
          <span className="m3-chip" title="当前阶段">{run.stage_zh ?? STAGE_ZH[run.stage]}</span>
          <span className="repro-muted" title="Agent 运行时长"><Clock aria-hidden className="inline size-4" /> {fmtDuration(run.active_s)}</span>
          <span className="repro-muted" data-testid="repro-cost" title="模型费用（估算）">¥{(run.cost_cny ?? 0).toFixed(3)}</span>
          {run.usage?.cache_hit_rate != null ? <span className="repro-muted" title="前缀缓存命中率">缓存 {Math.round(run.usage.cache_hit_rate * 100)}%</span> : null}
          {run.report_md ? <a className="m3-btn m3-btn--outlined" href={reproBundleUrl(run.id)} download>下载复现资料包</a> : null}
          {running ? (
            <button type="button" className="m3-btn m3-btn--outlined" onClick={() => cancel.mutate({ id: run.id, input: null })}>
              <Square aria-hidden className="size-4" />停止
            </button>
          ) : null}
        </div>
      </header>
      <div className="repro-wb-grid">
        <Timeline run={run} />
        <section className="repro-center" aria-label="运行日志">
          <ReproPlanPanel run={run} onRevised={(next) => navigate(routePaths.repro.run(next.id))} />
          {run.readonly ? <p className="m-4 text-sm text-m3-on-surface-variant" role="status">历史报告可读；不自动恢复旧进程或重跑命令。</p> : null}
          {run.recoverable ? <div className="m-4 space-y-2">
            <p className="text-sm text-m3-on-surface-variant">服务确认此尝试尚未执行任何仓库命令。可创建新尝试，核对后再开始执行。</p>
            <button className="m3-btn m3-btn--tonal" disabled={cont.isPending}
              onClick={() => cont.mutate({ id: run.id, input: '' }, { onSuccess: (next) => navigate(routePaths.repro.run(next.id)) })}>创建安全的新尝试</button>
          </div> : null}
          {run.unavailable_evidence?.length ? <p className="m-4 text-sm text-m3-error" role="status">{run.evidence_notice ?? '部分证据文件已不可用，以下保留当时的结论与日志索引。'}</p> : null}
          <LogPane run={run} />
          {run.error ? <p className="repro-err">{run.error}</p> : null}
          {canContinue ? (
            <form
              className="repro-continue"
              onSubmit={(e) => {
                e.preventDefault()
                if (!text.trim()) return
                cont.mutate({ id: run.id, input: text.trim() })
                setText('')
              }}
            >
              <input
                className="repro-qinput"
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={run.status === 'done' ? '还想让 Agent 再试点什么？' : '补充信息或指示（例如实验室服务器地址与用法），然后继续'}
                aria-label="继续指示"
              />
              <button type="submit" className="m3-btn m3-btn--tonal" disabled={!text.trim() || cont.isPending}>继续</button>
            </form>
          ) : null}
          {cont.error || cancel.error ? <p className="repro-err" role="alert">操作未完成，请刷新核对运行状态后重试。</p> : null}
        </section>
        <SidePane run={run} />
      </div>
    </div>
  )
}
