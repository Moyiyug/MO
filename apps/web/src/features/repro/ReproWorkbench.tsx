import {
  AlertTriangle, Check, ChevronRight, CircleDashed, Clock, FileText, Loader2, Square, Stethoscope, TerminalSquare, Wrench, X,
} from 'lucide-react'
import { type MouseEvent, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { MOError } from '@/api/client'
import { useKernelApprovals } from '@/api/kernel'
import {
  ACTIVE, getReproRequestReceipt, reproBundleUrl, reproLogUrl, type ReproRun, type ReproStep, useAnswerRepro, useCancelRepro, useContinueRepro, useReproRun,
} from '@/api/repro'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { WorkspaceHeader } from '@/components/common/WorkspaceHeader'
import { Button } from '@/components/ui/button'
import { routePaths } from '@/app/routePaths'
import { KernelApprovalCard } from '@/features/kernel/KernelApprovalDialog'
import { useInlineApprovalSession } from '@/features/kernel/inlineApprovals'
import { useKernelApprovalDecision } from '@/features/kernel/useKernelApprovalDecision'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'

import { QuestionForm } from './QuestionCard'
import { ReproPlanPanel } from './ReproPlanPanel'
import {
  argSummary, buildLog, callError, callOutcome, OUTCOME_ZH, CATEGORY_ZH, collapseSteps, commandSummary, fmtDuration, REPRO_ACTION_ERROR, roundTime, STAGE_ZH, STAGES, stageStates, STATUS_ZH, stepsByStage, TOOL_ZH, toolMix, VERDICT_ZH,
} from './reproView'

function statusBadge(status: string) {
  const cls = status === 'done' ? 'ok' : ['needs_user', 'awaiting_approval', 'approved'].includes(status) ? 'wait' : ACTIVE.includes(status as never) ? 'run' : status === 'failed' || status === 'blocked' ? 'bad' : 'draft'
  return <span className={`m3-badge m3-badge--${cls}`} data-testid="repro-status">{STATUS_ZH[status] ?? status}</span>
}

function metricUnit(unit?: string) {
  if (unit === 'percent') return '%'
  if (unit === 'number') return '数值'
  return unit ?? '—'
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
                  <li key={st.id} id={`repro-step-${st.id}`} data-status={st.status}>
                    <StepIcon step={st} />
                    <div className="repro-step-detail">
                      {st.purpose ? <span className="repro-step-purpose">{st.purpose}</span> : null}
                      <details className="repro-muted">
                        <summary className="break-all">{commandSummary(st.command, st.argv)}</summary>
                        <pre className="repro-term repro-term--sm">{st.command}</pre>
                      </details>
                      {count > 1 ? <span className="repro-tl-repeat" data-testid="repro-step-repeat"> ×{count}</span> : null}
                      {error ? <span className="repro-tl-err" data-testid="repro-step-error">{run.recovery_state?.step_id === st.id
                        ? CATEGORY_ZH[run.recovery_state.category] ?? '安装失败，请查看恢复选项'
                        : REPRO_ACTION_ERROR[st.outcome ?? ''] ?? error}</span> : null}
                      {st.status !== 'running' ? <span className="block text-xs text-m3-on-surface-variant">
                        {st.exit_code == null ? '未执行完成' : `程序退出 ${st.exit_code}`} · {st.verified ? '验证通过' : '验证未通过'}
                        {st.finished != null ? ` · 命令耗时 ${fmtDuration(st.finished - st.started)}` : ''}
                      </span> : null}
                      {run.unavailable_evidence?.includes(st.id) && st.observations?.length ? (
                        <p className="repro-muted">实测值未获得 · 日志文件已不可用</p>
                      ) : st.observations?.map((obs) => (
                        <details key={obs.id} className="repro-muted">
                          <summary>{obs.metric} = {obs.value}{obs.unit === 'percent' ? '%' : ''} · 日志第 {obs.line} 行</summary>
                          {obs.text ? <pre className="repro-term repro-term--sm">{obs.text}</pre> : null}
                          <a href={reproLogUrl(run.id, st.id)} target="_blank" rel="noreferrer">打开完整输出</a>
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
      {call.result !== '{}' ? <pre className="repro-term">{call.result ?? '…'}</pre> : null}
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
  const cur = run.steps?.at(-1)
  const lastOutput = [...(run.steps ?? [])].reverse().find((step) => step.last_output_at != null)?.last_output_at
  return (
    <div className="repro-live" data-testid="repro-live" role="status">
      <Loader2 className="repro-spin" aria-hidden />
      <strong>{run.stage_zh ?? STAGE_ZH[run.stage]}</strong>
      {cur ? <code className="repro-call-arg">最新步骤 {commandSummary(cur.command, cur.argv)}</code> : <span className="repro-muted">正在准备下一步…</span>}
      {lastOutput != null ? <span className="repro-muted ml-auto">最近输出 {new Date(lastOutput * 1000).toLocaleTimeString()}</span> : null}
    </div>
  )
}

function focusPendingAction(event: MouseEvent<HTMLAnchorElement>) {
  const target = document.getElementById(event.currentTarget.hash.slice(1))
  if (!target) return
  event.preventDefault()
  target.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'nearest' })
}

function SidePane({ run, decision, mine }: {
  run: ReproRun
  decision: ReturnType<typeof useKernelApprovalDecision>
  mine: NonNullable<ReturnType<typeof useKernelApprovals>['data']>
}) {
  const answer = useAnswerRepro()
  const diag = [...(run.diagnoses ?? [])].filter((d) => !(d.category === 'unknown' && d.confidence < 0.3)).reverse().slice(0, 4)
  const targetMetrics = run.target_metrics ?? []
  const metrics = targetMetrics.length ? targetMetrics : run.comparison?.rows ?? []
  const target = run.verification_target ?? run.plan?.target
  const env = run.env as { os?: { name?: string; system?: string }; gpu_summary?: string; python?: { version: string }[]; disk_free_gb?: number; memory_gb?: number } | undefined
  return (
    <aside className="repro-side" aria-label="诊断与交互">
      {mine.map((a) => (
        <section key={a.id} id={`repro-permission-${a.id}`} tabIndex={-1} className="repro-panel repro-panel--warn" data-testid="repro-approval">
          <h3>需要你的许可</h3>
          <KernelApprovalCard approval={a} busy={decision.isBusy(a.id)} onAnswer={(outcome) => decision.submit(a.id, outcome)} />
        </section>
      ))}
      {(run.allowed_actions ? run.allowed_actions.includes('answer') : !run.readonly) && run.pending_questions.length ? (
        <section id="repro-pending-questions" tabIndex={-1} className="repro-panel repro-panel--ask">
          <h3>{run.pending_questions.some((question) => question.kind === 'scale') ? '等待你确认运行规模' : `等待补充信息（第 ${run.question_rounds} 轮）`}</h3>
          <QuestionForm
            key={run.pending_questions.map((q) => q.id).join()}
            questions={run.pending_questions}
            busy={answer.isPending}
            onSubmit={(answers) => answer.mutate({ id: run.id, input: answers })}
          />
          {answer.error ? <p className="repro-err" role="alert">补充信息提交失败，请核对当前运行状态。</p> : null}
        </section>
      ) : null}
      {run.recovery_state ? (
        <section className="repro-panel repro-panel--warn" aria-label="安装恢复">
          <h3>安装恢复 · {CATEGORY_ZH[run.recovery_state.category] ?? '需要核对'}</h3>
          <a className="text-m3-primary" href={`#repro-step-${run.recovery_state.step_id}`}>查看失败步骤</a>
          <ul className="space-y-2">
            {run.recovery_state.options.map((option) => (
              <li key={option.id}><strong>{option.label}</strong><p className="repro-muted">{option.reason}{option.requires_approval ? ' 此操作需要确认。' : ''}</p></li>
            ))}
          </ul>
          {run.recovery_state.cache_missing?.length ? <p className="repro-muted">离线材料缺少 {run.recovery_state.cache_missing.join('、')}</p> : null}
        </section>
      ) : null}
      {run.verdict || metrics.length ? (
        <section className="repro-panel" data-testid="repro-verdict" data-verdict={run.verdict}>
          <h3>{run.verdict ? '结论' : '目标指标'}</h3>
          {run.verdict ? <p className="repro-verdict">{run.verification?.target_verified
            ? run.verification.kind === 'test_suite' ? '目标测试已验证' : '示例已验证'
            : run.verdict_zh ?? VERDICT_ZH[run.verdict]}</p> : null}
          <p className="repro-muted">{target
            ? `验收范围：${target.description}。`
            : '尚未固定验收目标，本次只记录局部验证。'}</p>
          {run.verification?.reason ? <p className="repro-muted">{run.verification.reason}</p> : null}
          {run.summary ? <p className="repro-muted repro-clamp" title="完整内容见中间的复现报告">{run.summary}</p> : null}
          {metrics.length ? (
            <table className="repro-cmp">
              <thead><tr><th>指标</th><th>{targetMetrics.length ? '预期值' : '参考值'}</th><th>实测值</th><th>单位</th><th>步骤</th></tr></thead>
              <tbody>
                {metrics.map((r) => {
                  const evidence = r.evidence && !run.unavailable_evidence?.includes(r.evidence.step_id) ? r.evidence : null
                  const actualUnit = evidence?.unit
                  return <tr key={r.metric}><td>{r.metric}</td><td>{r.paper ?? '未获得'}</td>
                    <td>{evidence && r.ours != null ? r.ours : '未获得'}</td><td>{metricUnit(r.unit)}{actualUnit && actualUnit !== r.unit ? `（实测 ${metricUnit(actualUnit)}）` : ''}</td>
                    <td>{evidence ? <a href={`#repro-step-${evidence.step_id}`}>日志第 {evidence.line} 行</a> : '未获得'}</td>
                  </tr>
                })}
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
              {d.category !== run.recovery_state?.category && d.category !== 'network' && d.evidence_lines[0]
                ? <pre className="repro-term repro-term--sm">{d.evidence_lines.slice(0, 3).join('\n')}</pre> : null}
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
  const approvals = useKernelApprovals(true, false)
  const decision = useKernelApprovalDecision(approvals, (sessionId) => sessionId === run?.session_id)
  const mine = (approvals.data ?? []).filter((approval) => approval.session_id === run?.session_id)
  const cont = useContinueRepro()
  const cancel = useCancelRepro()
  const [text, setText] = useState('')
  const draftRevision = useRef(0)
  const submittedRequest = useRef<{ id: string; text: string; client_request_id: string; revision: number; recovering: boolean } | null>(null)
  const composing = useRef(false)
  const [continuationIssue, setContinuationIssue] = useState<{ message: string; submittedRounds?: number; recovering: boolean; checked?: boolean; requestId?: string }>()
  const [checkingContinuation, setCheckingContinuation] = useState(false)
  const [clock, setClock] = useState(Date.now)
  useEffect(() => {
    if (!run?.timer_running || !run.observed_at) return
    const receivedAt = q.dataUpdatedAt ?? Date.parse(run.observed_at)
    const interval = window.setInterval(() => {
      const now = Date.now()
      setClock(now)
      if (now - receivedAt >= 5000) window.clearInterval(interval)
    }, 250)
    return () => window.clearInterval(interval)
  }, [q.dataUpdatedAt, run?.observed_at, run?.timer_running])
  if (q.isLoading && !run) return <div className="repro-empty p-8"><ActionFeedback state="loading" /></div>
  if (!run && q.error instanceof MOError && q.error.status === 404) return <div className="repro-empty p-8">
    <ActionFeedback state="read-error" title="找不到这次复现"
      action={<Button variant="outline" asChild><Link to={routePaths.repro.list()}>返回复现列表</Link></Button>} />
  </div>
  if (!run) return <div className="repro-empty p-8">
    <ActionFeedback state="read-error" title="复现读取失败" description="暂时无法取得运行详情。"
      action={<Button variant="outline" onClick={() => void q.refetch()}>重新读取</Button>} />
  </div>
  const running = ACTIVE.includes(run.status)
  const canContinue = run.allowed_actions ? run.allowed_actions.includes('continue') : !running && !run.readonly && !run.pending_questions.some((question) => question.blocking !== false) && !['awaiting_approval', 'approved', 'interrupted'].includes(run.status)
  const elapsed = roundTime(run, clock, q.dataUpdatedAt)
  const mustCheckContinuation = continuationIssue?.submittedRounds !== undefined && !continuationIssue.checked

  function submitContinuation(current: ReproRun, input: string, recovering = false, retryOriginal = false) {
    if (cont.isPending || checkingContinuation || mustCheckContinuation) return
    if (continuationIssue?.requestId && !retryOriginal) return
    const modern = current.allowed_actions !== undefined
    const request = retryOriginal ? submittedRequest.current : modern ? {
      id: current.id, text: input, client_request_id: crypto.randomUUID(), revision: draftRevision.current, recovering,
    } : null
    if (request) submittedRequest.current = request
    const submittedRevision = request?.revision ?? draftRevision.current
    setContinuationIssue(undefined)
    const unknown = () => setContinuationIssue({
      message: '结果待核对，暂时无法确认请求是否已接收。',
      submittedRounds: current.rounds ?? 0,
      recovering,
      requestId: request?.client_request_id,
    })
    cont.mutate({ id: current.id, input: request ? { text: request.text, client_request_id: request.client_request_id } : input }, {
      onSuccess(next) {
        if (!next?.id || (!recovering && next.id !== current.id) || (request && (
          next.request_receipt?.request_id !== request.client_request_id || next.request_receipt?.source_run_id !== current.id))) {
          unknown()
          return
        }
        if (recovering) navigate(routePaths.repro.run(next.id))
        else if (draftRevision.current === submittedRevision) setText('')
        submittedRequest.current = null
        setContinuationIssue(undefined)
      },
      onError(error) {
        if (!retryOriginal && error instanceof MOError && error.status === 422) {
          submittedRequest.current = null
          setContinuationIssue({
            message: '继续指示未通过校验，内容已保留。请将说明控制在 10000 字以内，修正后重新提交。',
            recovering,
          })
          return
        }
        if (request || !(error instanceof MOError) || error.status === 0 || error.status === 504) {
          unknown()
          return
        }
        setContinuationIssue({
          message: REPRO_ACTION_ERROR[error.errorCode] ?? '继续请求提交失败，可以手动重试。',
          submittedRounds: error.status === 409 ? current.rounds ?? 0 : undefined,
          recovering,
        })
      },
    })
  }

  async function checkContinuation() {
    if (!continuationIssue || checkingContinuation) return
    setCheckingContinuation(true)
    try {
      if (continuationIssue.requestId && submittedRequest.current) {
        const original = submittedRequest.current
        const result = await getReproRequestReceipt(original.id, original.client_request_id)
        if (result.receipt) {
          if (result.receipt.action !== 'continue' || result.receipt.source_run_id !== original.id || result.receipt.request_id !== original.client_request_id) {
            throw new Error('unconfirmed receipt')
          }
          if (original.recovering) navigate(routePaths.repro.run(result.receipt.run_id))
          else if (draftRevision.current === original.revision) setText('')
          submittedRequest.current = null
          setContinuationIssue(undefined)
          void q.refetch()
          return
        }
        await q.refetch({ throwOnError: true })
        setContinuationIssue({ ...continuationIssue, checked: true,
          message: '尚未查到接收记录。可重试原请求；当前新修改会保留。' })
        return
      }
      const { data } = await q.refetch({ throwOnError: true })
      if (!data) return
      const changed = continuationIssue.recovering
        ? !data.recoverable || Boolean(data.recovery_candidate_id)
        : (data.rounds ?? 0) !== continuationIssue.submittedRounds || ACTIVE.includes(data.status)
      setContinuationIssue({
        ...continuationIssue,
        checked: !changed,
        message: changed
          ? '运行状态已变化，请先查看当前记录。请求的接收结果仍待确认。'
          : '已核对运行状态，尚无法确认服务是否收到原请求。确认需要继续后可手动提交。',
      })
    } catch {
      setContinuationIssue({ ...continuationIssue, message: '读取失败，结果仍待核对。' })
    } finally {
      setCheckingContinuation(false)
    }
  }

  const hasQuestions = (run.allowed_actions ? run.allowed_actions.includes('answer') : !run.readonly) && run.pending_questions.length > 0
  const scaleQuestion = run.pending_questions.some((question) => question.kind === 'scale')
  return (
    <div className="repro-wb" data-testid="repro-workbench" data-status={run.status}>
      <WorkspaceHeader className="repro-wb-bar" title={run.title} titleHint={run.title} titleClassName="repro-title"
        description={<p className="repro-muted truncate">{run.repo_url}{run.paper_ref ? ` · ${run.paper_ref}` : ''}</p>}
        actions={<div className="repro-wb-meta">
          {statusBadge(run.status)}
          <span className="m3-chip" title="当前阶段">{run.stage_zh ?? STAGE_ZH[run.stage]}</span>
          <span className="repro-muted" data-testid="repro-round-time"><Clock aria-hidden className="inline size-4" /> 累计轮次时间 {fmtDuration(elapsed.seconds)}{elapsed.stale ? ' · 状态待同步' : ''}</span>
          <span className="repro-muted" data-testid="repro-cost" title="模型费用（估算）">¥{(run.cost_cny ?? 0).toFixed(3)}</span>
          {run.usage?.cache_hit_rate != null ? <span className="repro-muted" title="前缀缓存命中率">缓存 {Math.round(run.usage.cache_hit_rate * 100)}%</span> : null}
          {run.report_md ? <a className="m3-btn m3-btn--outlined" href={reproBundleUrl(run.id)} download>下载复现资料包</a> : null}
          {(run.allowed_actions ? run.allowed_actions.includes('cancel') : running) ? (
            <button type="button" className="m3-btn m3-btn--outlined" onClick={() => cancel.mutate({ id: run.id, input: null })}>
              <Square aria-hidden className="size-4" />停止
            </button>
          ) : null}
        </div>}
      />
      {q.isError ? (
        <ActionFeedback state="stale" className="repro-refresh-feedback" description="仍显示上次读取的运行详情。"
          action={<Button variant="outline" size="sm" onClick={() => void q.refetch()}>重新读取</Button>} />
      ) : null}
      {mine.length || hasQuestions || decision.hasFeedback ? (
        <section className="repro-pending" aria-label="当前待处理">
          {mine.length || hasQuestions ? <div className="repro-pending-links">
            <span>当前待处理</span>
            {mine.length ? <a className="m3-btn m3-btn--tonal" href={`#repro-permission-${mine[0].id}`} onClick={focusPendingAction}>查看待处理许可{mine.length > 1 ? `（${mine.length}）` : ''}</a> : null}
            {hasQuestions ? <a className="m3-btn m3-btn--tonal" href="#repro-pending-questions" onClick={focusPendingAction}>{scaleQuestion ? '确认运行规模' : '补充信息'}</a> : null}
          </div> : null}
          {decision.feedback}
        </section>
      ) : null}
      <div className="repro-wb-grid">
        <Timeline run={run} />
        <section className="repro-center" aria-label="运行日志">
          <ReproPlanPanel run={run} onRevised={(next) => navigate(routePaths.repro.run(next.id))}
            onRefresh={() => q.refetch({ throwOnError: true })} />
          {run.readonly ? <p className="m-4 text-sm text-m3-on-surface-variant" role="status">历史报告可读；不自动恢复旧进程或重跑命令。</p> : null}
          {run.recoverable && (run.allowed_actions === undefined || run.allowed_actions.includes('continue')) ? <div className="m-4 space-y-2">
            <p className="text-sm text-m3-on-surface-variant">服务确认此尝试尚未执行任何仓库命令。可创建新尝试，核对后再开始执行。</p>
            <button className="m3-btn m3-btn--tonal" disabled={cont.isPending || mustCheckContinuation || checkingContinuation}
              onClick={() => submitContinuation(run, '', true)}>创建安全的新尝试</button>
          </div> : null}
          {run.unavailable_evidence?.length ? <p className="m-4 text-sm text-m3-error" role="status">{run.evidence_notice ?? '部分证据文件已不可用，以下保留当时的结论与日志索引。'}</p> : null}
          <LogPane run={run} />
          {run.error ? <p className="repro-err">{(run.error_code && REPRO_ACTION_ERROR[run.error_code]) || run.error}</p> : null}
          {canContinue || text || continuationIssue ? (
            <form
              className="repro-continue"
              onSubmit={(e) => {
                e.preventDefault()
                if (canContinue && text.trim()) submitContinuation(run, text.trim())
              }}
            >
              <textarea
                className="repro-qinput"
                value={text}
                rows={2}
                onCompositionStart={() => { composing.current = true }}
                onCompositionEnd={() => { composing.current = false }}
                onKeyDown={(event) => {
                  if (!shouldSubmitOnEnter(event, composing.current)) return
                  event.preventDefault()
                  event.currentTarget.form?.requestSubmit()
                }}
                onChange={(e) => {
                  draftRevision.current += 1
                  setText(e.target.value)
                }}
                placeholder={run.status === 'done' ? '还想让 Agent 再试点什么？' : '补充信息或指示（例如实验室服务器地址与用法），然后继续'}
                aria-label="继续指示"
              />
              <button type="submit" className="m3-btn m3-btn--tonal"
                disabled={!canContinue || !text.trim() || cont.isPending || !!continuationIssue?.requestId || mustCheckContinuation || checkingContinuation}>
                {cont.isPending ? '正在提交…' : '继续'}
              </button>
            </form>
          ) : null}
          {continuationIssue ? <div className="repro-action-feedback">
            <p className="repro-err" role="alert">{continuationIssue.message}</p>
            {mustCheckContinuation ? <button type="button" className="m3-btn m3-btn--outlined" disabled={checkingContinuation}
              onClick={() => void checkContinuation()}>{checkingContinuation ? '正在核对…' : '核对运行状态'}</button> : null}
            {continuationIssue.requestId && continuationIssue.checked ? <button type="button" className="m3-btn m3-btn--outlined"
              disabled={cont.isPending || checkingContinuation} onClick={() => submitContinuation(run, '', continuationIssue.recovering, true)}>重试原请求</button> : null}
          </div> : null}
          {cancel.error ? <p className="repro-err" role="alert">停止请求未确认，请核对运行状态。</p> : null}
        </section>
        <SidePane run={run} decision={decision} mine={mine} />
      </div>
    </div>
  )
}
