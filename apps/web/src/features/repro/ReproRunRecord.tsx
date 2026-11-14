import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Check, ChevronRight, FileClock, TerminalSquare } from 'lucide-react'
import { MOError } from '@/api/client'
import { reproLogUrl, useReproLog, type ReproRun, type ReproStep } from '@/api/repro'
import { collapseSteps, commandSummary, fmtDuration, logLineId, STAGES, STAGE_ZH, stageStates, stepError, stepsByStage, TOOL_ZH } from './reproView'

export type ReproEvidenceTarget = { step: string; stream?: 'stdout' | 'stderr'; line?: number; key: number }

function StepLogs({ run, step, target, onReveal }: { run: ReproRun; step: ReproStep; target?: ReproEvidenceTarget; onReveal: (id: string) => void }) {
  const [selected, setSelected] = useState<'stdout' | 'stderr'>('stdout')
  const [opened, setOpened] = useState(false)
  // An explicit evidence request takes precedence until the reader selects another stream.
  const [handled, setHandled] = useState<number>()
  const requested = target?.step === step.id && target.stream && handled !== target.key
  const stream = requested ? target.stream! : selected
  const visible = opened || Boolean(requested)
  const log = useReproLog(run.id, step.id, stream, visible)
  const revealed = useRef<string | undefined>(undefined)
  useEffect(() => {
    if (!requested) return
    const line = target?.line ?? 1
    const available = log.data !== undefined && log.data.length > 0 && line <= log.data.split(/\r?\n/).length
    const destination = available ? logLineId(step.id, stream, line) : `repro-log-${step.id}`
    const intent = `${target?.key}:${destination}`
    if (revealed.current === intent) return
    revealed.current = intent
    onReveal(destination)
  }, [requested, log.data, target?.key, target?.line, step.id, stream, onReveal])
  return <div className="repro-step-logs">
    <div className="repro-log-actions" aria-label={`步骤 ${step.seq} 完整日志`}>
      {(['stdout', 'stderr'] as const).map((name) => <button type="button" key={name} className="m3-btn m3-btn--tonal"
        aria-expanded={visible && stream === name} aria-controls={`repro-log-${step.id}`} onClick={() => {
          setHandled(target?.key); setSelected(name); setOpened(true)
        }}><TerminalSquare size={16} aria-hidden="true" />完整 {name}</button>)}
    </div>
    {visible ? <section id={`repro-log-${step.id}`} tabIndex={-1} className="repro-log-reader" aria-label={`${stream} 完整日志`}>
      <div className="repro-log-reader-heading"><strong>{stream}</strong><a href={reproLogUrl(run.id, step.id, stream)} target="_blank" rel="noreferrer">独立打开日志</a></div>
      {log.isPending ? <p role="status">正在读取 {stream} 日志…</p> : null}
      {log.isError ? <div role="alert"><p>{log.error instanceof MOError && log.error.status === 404
        ? '日志不可用或校验失败，无法核查这份输出。' : '日志读取失败，请重试。'}</p>
        <button type="button" className="m3-btn m3-btn--outlined" onClick={() => void log.refetch()}>重新读取日志</button></div> : null}
      {log.data !== undefined ? log.data.length === 0 ? <p>日志已读取，内容为空。</p> : <pre className="repro-numbered-log" aria-label={`${stream} 日志内容`}>
        {log.data.split(/\r?\n/).map((text, index) => <span key={index} tabIndex={-1} id={logLineId(step.id, stream, index + 1)}
          data-selected={target?.step === step.id && target.stream === stream && target.line === index + 1 || undefined}><span className="repro-line-number" aria-hidden="true">{index + 1}</span>{text || ' '}</span>)}
      </pre> : null}
      {log.data !== undefined && target?.step === step.id && target.line && target.line > log.data.split(/\r?\n/).length ? <p role="alert">指定行不在当前日志中，无法核查该引用。</p> : null}
    </section> : null}
  </div>
}

function StepRecord({ run, step, target, onReveal }: { run: ReproRun; step: ReproStep; target?: ReproEvidenceTarget; onReveal: (id: string) => void }) {
  const unavailable = run.unavailable_evidence?.includes(step.id)
  const error = stepError(step)
  return <article id={`repro-step-${step.id}`} tabIndex={-1} className="repro-step-card" data-status={step.status} aria-label={`步骤 ${step.seq} ${step.purpose || commandSummary(step.command, step.argv)}`}>
    <header><span className="repro-step-number">{String(step.seq).padStart(2, '0')}</span><div><h3>{step.purpose || commandSummary(step.command, step.argv)}</h3>
      <p>{step.status === 'running' ? '运行中' : step.verified ? '此步骤验证通过' : '此步骤未验证'}{step.exit_code != null ? ` · 程序退出 ${step.exit_code}` : ''}
        {step.finished != null ? ` · ${fmtDuration(step.finished - step.started)}` : ''}</p></div></header>
    <details className="repro-command-disclosure"><summary>查看完整命令</summary><pre className="repro-term">{step.command}</pre></details>
    {error ? <p className="repro-err" data-testid="repro-step-error">{error}</p> : null}
    {unavailable ? <p className="repro-result-notice">实测值未获得 · 日志文件已不可用</p> : step.observations?.map((obs) => <a className="repro-observation" key={obs.id}
      href={`#${logLineId(step.id, obs.stream, obs.line)}`} data-repro-step={step.id} data-repro-stream={obs.stream} data-repro-line={obs.line}>
      <span>{run.readonly ? '历史记录值：' : ''}{obs.metric} = <strong>{obs.value}{obs.unit === 'percent' ? '%' : ''}</strong></span><span>日志第 {obs.line} 行<ChevronRight size={16} aria-hidden="true" /></span></a>)}
    <StepLogs run={run} step={step} target={target} onReveal={onReveal} />
  </article>
}

function ApprovalHistory({ run }: { run: ReproRun }) {
  const events = run.timeline ?? []
  const approvals = events.filter((item) => item.type === 'approval' || item.type === 'approval_decided')
  const ids = [...new Set(approvals.map((item) => item.approval_id))]
  const labels: Record<string, string> = { 'allowed-once': '允许一次', rejected: '已拒绝', cancelled: '已取消', unavailable: '未获得许可' }
  return <section className="repro-audit" aria-label="授权历史"><details className="repro-record-disclosure">
    <summary><FileClock aria-hidden="true" size={20} /><h2>授权历史</h2><span className="repro-record-count">{ids.length} 项决定</span><ChevronRight className="repro-record-chevron" size={18} aria-hidden="true" /></summary>
    <div className="repro-record-disclosure-body">
    <p className="repro-muted">许可只针对当时的请求。允许一次不代表命令已经执行。</p>
    {!ids.length ? <p className="repro-muted">尚无授权记录。</p> : ids.map((id) => {
      const ask = events.find((item) => item.type === 'approval' && item.approval_id === id)
      const decision = events.find((item) => item.type === 'approval_decided' && item.approval_id === id)
      const request = ask?.type === 'approval' ? ask : undefined
      const outcome = decision?.type === 'approval_decided' ? decision.outcome : undefined
      const detail = request?.detail
      const returned = request?.call_id && events.some((item) => item.type === 'tool' && item.call_id === request.call_id)
      const object = detail?.argv?.length ? JSON.stringify(detail.argv) : detail?.command || detail?.url || detail?.path
      return <details className="repro-audit-row" key={id}><summary><span>{request ? TOOL_ZH[request.tool] ?? request.tool : '历史许可'}</span>
        <strong>{outcome ? labels[outcome] ?? '决定待核对' : '未记录决定'}</strong><time>{new Date((decision?.ts ?? request?.ts ?? 0) * 1000).toLocaleString()}</time></summary>
        <dl><dt>请求原因</dt><dd>{request?.reason || '未保存'}</dd><dt>授权对象</dt><dd>{object ? <pre>{object}</pre> : '旧记录未保存授权对象'}</dd>
          <dt>授权范围</dt><dd>{detail?.scope || (detail?.effect ? `${({ exec: '执行命令', network: '访问网络', write: '写入文件', read: '读取文件' } as Record<string, string>)[detail.effect] ?? detail.effect} · 仅本次请求` : '旧记录未保存授权范围')}</dd>
          {detail?.cwd ? <><dt>工作目录</dt><dd>{detail.cwd}</dd></> : null}
          {detail?.network?.length ? <><dt>网络对象</dt><dd>{detail.network.join('、')}</dd></> : null}
          <dt>执行记录</dt><dd>{outcome === 'rejected' ? '此请求已拒绝，未获执行授权。' : returned ? '有工具返回记录；不等于验证通过。' : '未找到关联工具返回记录，不能确认已执行。'}</dd></dl>
      </details>
    })}</div></details>
  </section>
}

export function ReproRunRecord({ run, target, onReveal, children }: { run: ReproRun; target?: ReproEvidenceTarget; onReveal: (id: string) => void; children: ReactNode }) {
  const groups = collapseSteps(run.steps)
  const [expansion, setExpansion] = useState<{ steps: Record<string, boolean>; targetKey?: number }>(() => ({
    steps: Object.fromEntries(groups.flatMap((group) => group.steps.map((step) => [step.id, group.count === 1]))),
  }))
  // Reading state belongs to stable step IDs, not a transient grouping. Merges keep
  // any already-open reader visible; splits and appended steps retain that choice.
  let nextSteps = expansion.steps
  for (const group of groups) {
    const known = group.steps.filter((step) => step.id in nextSteps)
    const open = known.length ? known.some((step) => nextSteps[step.id]) : group.count === 1
    for (const step of group.steps) if (!(step.id in nextSteps)) nextSteps = { ...nextSteps, [step.id]: open }
  }
  let nextTargetKey = expansion.targetKey
  if (target && target.key !== expansion.targetKey) {
    const group = groups.find((item) => item.steps.some((step) => step.id === target.step))
    if (group) {
      nextSteps = { ...nextSteps, ...Object.fromEntries(group.steps.map((step) => [step.id, true])) }
      nextTargetKey = target.key
    }
  }
  if (nextSteps !== expansion.steps || nextTargetKey !== expansion.targetKey) setExpansion({ steps: nextSteps, targetKey: nextTargetKey })
  const groupByStep = new Map(groups.flatMap((group) => group.steps.map((step) => [step.id, group] as const)))
  const revealed = useRef<number | undefined>(undefined)
  useEffect(() => {
    if (!target || target.stream || revealed.current === target.key) return
    revealed.current = target.key
    onReveal(`repro-step-${target.step}`)
  }, [target, onReveal])
  const states = stageStates(run)
  const stages = stepsByStage(run.steps)
  const hasConversation = Boolean(run.timeline?.some(event => ['assistant', 'note', 'stage'].includes(event.type)))
  const conversation = <section className="repro-record-log" aria-label="对话记录"><h2>对话记录</h2>{children}</section>
  return <div className="repro-records-workspace">
    {hasConversation ? conversation : null}
    <section className="repro-step-records" aria-label="执行步骤"><details className="repro-record-disclosure" open={!hasConversation}>
    <summary><TerminalSquare size={20} aria-hidden="true" /><h2>执行步骤</h2><span className="repro-record-count">{run.steps?.length ?? 0} 次记录</span><ChevronRight className="repro-record-chevron" size={18} aria-hidden="true" /></summary>
    <div className="repro-record-disclosure-body">
    <details className="repro-context-card repro-stage-index"><summary>阶段与步骤索引</summary>
      <nav aria-label="复现步骤"><ol>{STAGES.map((stage) => <li key={stage} data-state={states[stage]} data-testid={`repro-stage-${stage}`}>
        <span>{states[stage] === 'done' ? <Check size={16} aria-hidden="true" /> : null}{STAGE_ZH[stage]}</span>
        {stages[stage]?.map((step) => <a key={step.id} href={`#repro-step-${step.id}`}>步骤 {step.seq}</a>)}</li>)}</ol></nav>
    </details>
      {!run.steps?.length ? <p className="repro-muted">尚无命令执行记录。</p> : run.steps.map((step) => {
        const group = groupByStep.get(step.id)!
        // A singleton has no group toggle, so its content must remain reachable.
        // Keep the saved choice for a genuine repeated group if it forms again.
        const open = group.count === 1 || group.steps.some((item) => nextSteps[item.id])
        return <div key={step.id} className="repro-record-entry">
          <button type="button" className="repro-repeat-toggle" hidden={group.count === 1 || group.steps[0].id !== step.id}
            aria-expanded={open} aria-controls={group.steps.map((item) => `repro-step-content-${item.id}`).join(' ')}
            onClick={() => setExpansion({ ...expansion, steps: { ...expansion.steps, ...Object.fromEntries(group.steps.map((item) => [item.id, !open])) } })}>
            {group.count > 1 && group.steps[0].id === step.id ? <><TerminalSquare size={20} aria-hidden="true" /><span>{commandSummary(group.step.command, group.step.argv)}</span><strong data-testid="repro-step-repeat">{group.count} 次执行</strong><ChevronRight className="repro-repeat-chevron" size={18} aria-hidden="true" /></> : null}
          </button>
          <div id={`repro-step-content-${step.id}`} hidden={!open}><StepRecord run={run} step={step} target={target} onReveal={onReveal} /></div>
        </div>
      })}
    </div></details></section>
    <ApprovalHistory run={run} />
    {!hasConversation ? conversation : null}
  </div>
}
