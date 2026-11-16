import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, ArrowUpRight, Check, ChevronDown, ClipboardList, Code2, FlaskConical, Gauge, History, Loader2, Pencil, Play, Square, TriangleAlert } from 'lucide-react'

import { reproLogUrl } from '@/api/repro'
import { studyError, useStudyAction } from '@/api/researchWorkspace'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import type { ResearchExperiment, ResearchExperimentsView, ResearchField, StudyRun, StudySpec, StudyVersion } from '@/types/researchWorkspace'
import { ResearchResult } from './ResearchResult'
import { ResearchStudyEditor } from './ResearchStudyEditor'
import { ResearchStudyLearning } from './ResearchStudyLearning'
import { researchFieldLabels } from './researchLabels'

const labels: Record<string, string> = {
  draft: '实验提案', needs_input: '待补充', awaiting_approval: '待批准', approved: '已批准',
  preparing: '核对运行环境', running: '运行中', done: '已结束', failed: '运行受阻',
  interrupted: '已中断', cancelled: '已取消', blocked: '执行受阻', stale: '状态待核对',
}

function versionLabel(version: StudyVersion, run?: StudyRun) {
  if (run?.result) return '有实测结果'
  return labels[run?.status ?? (version.review.blockers.length ? 'needs_input' : 'draft')] ?? '状态待核对'
}

function ResearchPlanDetails({ version, run }: { version: StudyVersion; run?: StudyRun }) {
  const review = version.review
  return <section className="ir-plan-details" aria-label="参数与比较条件">
    <p>{review.conditions.environment}</p><p>{review.conditions.ordering}</p><p>{review.conditions.held_constant}</p>
    <p>{review.conditions.feedback}</p>
    <dl className="ir-key-values">{Object.entries(review.settings).map(([key, value]) => <div key={key}>
      <dt>{review.settings_labels[key] ?? key}</dt><dd>{String(value)}</dd>
    </div>)}</dl>
    {run?.result && version.spec.rationale ? <p>{version.spec.rationale}</p> : null}
    {version.spec.references?.length ? <p>提案提供的参考：{version.spec.references.join('、')}</p> : null}
    {review.holdout_note ? <p className="ir-muted">{review.holdout_note}</p> : null}
    {run ? <div className="ir-command"><strong>固定执行入口</strong>
      <code>{run.command.slice(0, -1).join(' ')} {run.command.length > 1 ? '〈已核对参数〉' : ''}</code>
      <small>Python {run.python_version ?? '待确认'} · CPU · 最长 {run.command_seconds} 秒</small>
      <details><summary>查看实际参数</summary><pre><code>{run.command.at(-1)}</code></pre></details>
    </div> : null}
  </section>
}

function StudyProgress({ run }: { run?: StudyRun }) {
  const steps = ['准备', '批准', '执行', '结果']
  const current = !run ? 0 : run.status === 'awaiting_approval' ? 1
    : ['approved', 'preparing', 'running'].includes(run.status) ? 2 : 3
  return <ol className="ir-study-progress" aria-label="实验进度">{steps.map((label, index) => <li key={label}
    data-state={index === current ? 'current' : index < current ? 'complete' : 'upcoming'}
    aria-current={index === current ? 'step' : undefined}>
    <span aria-hidden="true">{index < current ? <Check size={11} /> : null}</span>{label}
  </li>)}</ol>
}

function PreparedCode({ version }: { version: StudyVersion }) {
  const preparation = version.preparation
  if (!preparation) return null
  return <details className="ir-detail ir-code-details">
    <summary><Code2 size={16} /> 查看代码差异 <ChevronDown size={15} /></summary>
    <p>{preparation.changes}</p>
    <dl className="ir-key-values"><div><dt>评估器指纹</dt><dd><code title={preparation.evaluator_hash}>{preparation.evaluator_hash.slice(0, 12)}</code></dd></div>
      <div><dt>来源快照</dt><dd><code title={preparation.source_hash}>{preparation.source_hash.slice(0, 12)}</code></dd></div>
      <div><dt>执行入口</dt><dd>{preparation.entrypoint}</dd></div>
      <div><dt>方法来源</dt><dd>{preparation.method_ref || '待补充'}</dd></div></dl>
    <p className="ir-muted">{preparation.validation}</p>
    {preparation.diff ? <pre tabIndex={0} aria-label="代码差异">{preparation.diff.split('\n').map((line, index) =>
      <span key={index} className={line.startsWith('+') ? 'ir-code-add' : line.startsWith('-') ? 'ir-code-remove' : ''}>{line || ' '}{'\n'}</span>,
    )}</pre> : null}
  </details>
}

function StudyFailure({ run }: { run: StudyRun }) {
  return <div className="ir-inline-alert" role="status"><TriangleAlert size={17} />
    <div><strong>{run.evidence_missing ? '实测依据暂不可读' : versionStatus(run.status)}</strong>
      <p>{run.evidence_missing ? '保存的观测需要可校验的原始日志。请打开运行记录核对。' : run.error || '这次尝试没有可核对的结构化观测。'}</p>
      <div className="ir-actions">
        {run.executed_step_id ? <a className="m3-btn m3-btn--text" href={reproLogUrl(run.id, run.executed_step_id, 'stderr')} target="_blank" rel="noreferrer">查看错误日志</a> : null}
        <Link className="m3-btn m3-btn--text" to={routePaths.repro.run(run.id)}>查看运行记录 <ArrowUpRight size={14} /></Link>
      </div>
    </div>
  </div>
}

function versionStatus(status: string) { return labels[status] ?? '等待核对' }

export function ResearchStudyCard({ cid, experiment, examples, archived, limitReached, requestedRun, onAsk, askDisabled, onCompare }: {
  cid: string; experiment: ResearchExperiment; examples: ResearchExperimentsView['examples']; archived: boolean
  limitReached: boolean; requestedRun?: { id: string; token: number } | null; onAsk?: (text: string) => void
  askDisabled?: boolean; onCompare?: (runId: string) => void
}) {
  const action = useStudyAction(cid)
  const [historical, setHistorical] = useState<number | null>(null)
  const [attempt, setAttempt] = useState<string | null>(null)
  const [editing, setEditing] = useState<StudySpec | null>(null)
  const [confirm, setConfirm] = useState<'approve' | 'start' | null>(null)
  const [seenRun, setSeenRun] = useState(0)
  const confirmFocus = useRef<HTMLButtonElement | null>(null)
  const actionTrigger = useRef<HTMLButtonElement | null>(null)
  const editorHeading = useRef<HTMLHeadingElement | null>(null)
  useEffect(() => {
    if (confirm && !action.isPending) confirmFocus.current?.focus({ preventScroll: true })
  }, [confirm, action.isPending])
  useEffect(() => {
    const heading = editorHeading.current
    if (editing && heading) {
      heading.scrollIntoView({ block: 'nearest' })
      heading.focus({ preventScroll: true })
    }
  }, [editing])
  if (requestedRun && requestedRun.token !== seenRun) {
    setSeenRun(requestedRun.token)
    const matched = experiment.versions.find(item => item.runs.some(run => run.id === requestedRun.id))
    if (matched) {
      setHistorical(matched.revision)
      setAttempt(requestedRun.id)
      setConfirm(null)
    }
  }
  const version = experiment.versions.find(item => item.revision === historical) ?? experiment.versions.at(-1)!
  const run = version.runs.find(item => item.id === attempt) ?? version.runs.at(-1)
  const status = run?.status ?? (version.review.blockers.length ? 'needs_input' : 'draft')
  const busy = status === 'preparing' || status === 'running'
  const stale = Object.keys(version.differences).length > 0
  const blockers = [...version.review.blockers, ...(!run ? [] : run.blockers)]
  const selectTitle = (method?: string | null) => method ? version.review.methods[method]?.label ?? method : '待确认'
  const pending = action.isPending
  const canEdit = !archived && version.revision === experiment.revision
  const previousResult = !run?.result && [...experiment.versions].reverse().find(item => item.runs.some(attempt => attempt.result))
  function dismissConfirmation() {
    setConfirm(null)
    requestAnimationFrame(() => actionTrigger.current?.focus({ preventScroll: true }))
  }
  const change = (type: 'approve' | 'start' | 'recover' | 'cancel') => {
    if (!run || action.isPending) return
    action.mutate({ type, id: experiment.id, revision: version.revision, run }, {
      onSuccess: () => {
        setAttempt(null); setConfirm(null)
        requestAnimationFrame(() => (actionTrigger.current ?? document.getElementById(`study-${experiment.id}`))?.focus({ preventScroll: true }))
      },
    })
  }

  function revise(suggestNext = false) {
    setHistorical(null); setAttempt(null); setConfirm(null); action.reset()
    const previous = experiment.versions.at(-1)!.spec
    const spec = suggestNext ? { ...previous, purpose: 'exploration' as const } : { ...previous }
    if (suggestNext && spec.domain === 'bandit' && spec.method === 'fixed_window') {
      setEditing({ ...spec, title: '自适应窗口是否进一步改善？', method: 'adaptive_window',
        rationale: '候选变体。保持基线和评估环境一致，核对短窗和漂移阈值。' })
    } else setEditing(spec)
  }

  return <article id={`study-${experiment.id}`} tabIndex={-1} className={`ir-study${run?.result ? ' ir-study-has-result' : ''}`} aria-label={version.spec.title}>
    <header className="ir-card-head">
      <span className="ir-icon" aria-hidden="true">{busy ? <Loader2 className="ir-spin" size={19} /> : <FlaskConical size={19} />}</span>
      <div><span className="ir-kicker">{versionLabel(version, run)}<span className="ir-dot" />方案 {version.revision}</span>
        <h3>{version.spec.title}</h3></div>
      {version.review.estimated_seconds != null && !run?.result ? <span className="ir-study-duration"><Gauge size={14} /> 约 {version.review.estimated_seconds} 秒</span> : null}
    </header>
    <p className="ir-study-question">{version.spec.question}</p>
    {!run?.result ? <StudyProgress run={run} /> : null}
    {experiment.versions.length > 1 || version.runs.length > 1 ? <div className="ir-version-select">
      {experiment.versions.length > 1 ? <label>方案版本<select aria-label="查看方案版本" value={version.revision} onChange={event => {
        setHistorical(Number(event.target.value)); setAttempt(null); setConfirm(null); setEditing(null)
      }}>{[...experiment.versions].reverse().map(item => <option key={item.revision} value={item.revision}>方案 {item.revision}{item.revision === experiment.revision ? ' · 最新' : ''}</option>)}</select></label> : null}
      {version.runs.length > 1 ? <label>运行尝试<select aria-label="查看运行尝试" value={run?.id} onChange={event => { setAttempt(event.target.value); setConfirm(null) }}>
        {[...version.runs].reverse().map(item => <option key={item.id} value={item.id}>尝试 {item.attempt} · {versionLabel(version, item)}</option>)}</select></label> : null}
      {version.revision !== experiment.revision ? <button type="button" className="m3-btn m3-btn--text" onClick={() => {
        setHistorical(null); setAttempt(null); setConfirm(null)
      }}>回到最新方案 <ArrowRight size={15} /></button> : previousResult ? <button type="button" className="m3-btn m3-btn--text" onClick={() => {
        setHistorical(previousResult.revision); setAttempt(previousResult.runs.findLast(item => item.result)?.id ?? null); setConfirm(null); setEditing(null)
      }}><History size={15} /> 查看上次结果</button> : null}
    </div> : null}
    {stale ? <details className="ir-detail ir-version-note"><summary>依据研究摘要 v{version.research_version} · 查看与当前差异 <ChevronDown size={15} /></summary>
      {Object.entries(version.differences).map(([field, diff]) => <div key={field} className="ir-change-diff">
        <span>{researchFieldLabels[field as ResearchField]}</span><del>{diff?.before || '原方案未填写此项'}</del><ins>{diff?.after || '当前未填写此项'}</ins>
      </div>)}
    </details> : null}

    {editing ? <section className="ir-revision-editor" aria-label="编辑实验方案">
      <h4 tabIndex={-1} ref={editorHeading}>编辑方案 · 保存为新版本</h4>
      {run?.result?.purpose === 'evaluation' ? <p className="ir-muted">上次的评估结果已查看，本轮默认切回探索与调参。</p> : null}
      <ResearchStudyEditor key={`${experiment.revision}-${editing.method ?? ''}`} initial={editing} examples={examples} isNew={false}
        saving={pending} onSave={spec => action.mutate({ type: 'revise', id: experiment.id, revision: experiment.revision, spec }, {
          onSuccess: () => setEditing(null),
        })} onCancel={() => { action.reset(); setEditing(null) }} />
    </section> : null}

    {!editing && !run?.result ? <div className="ir-brief">
      <div><span>基线</span><strong>{selectTitle(version.spec.baseline)}</strong></div>
      <div><span>待比较方法</span><strong>{selectTitle(version.spec.method)}</strong></div>
      <div><span>主指标</span><strong>{version.review.metric_label || version.review.metric || '待确认'}</strong></div>
    </div> : null}
    {!editing && !run?.result && version.spec.rationale ? <p className="ir-limitation">
      <strong>参数依据</strong>{' '}{version.spec.rationale}
    </p> : null}
    {!editing && !run?.result ? <ResearchStudyLearning key={`learning-${version.revision}`} version={version} onAsk={onAsk} disabled={askDisabled || pending} /> : null}
    {blockers.length > 0 ? <div className="ir-inline-alert" role="status"><TriangleAlert size={17} />
      <div><strong>方案还有待处理条件</strong><ul>{blockers.map(blocker => <li key={blocker}>{blocker}</li>)}</ul></div>
    </div> : null}
    {run?.result && !editing ? <ResearchResult version={version} run={run} onAsk={onAsk} askDisabled={askDisabled} onCompare={onCompare}
      onNext={canEdit ? () => revise(true) : undefined} /> : null}
    {busy ? <p className="ir-running" role="status"><Gauge size={17} /> {status === 'preparing' ? '正在校验来源和运行环境' : '正在执行已批准的评估命令'}</p> : null}
    {run && !run.result && !busy && !['awaiting_approval', 'approved'].includes(run.status) ? <StudyFailure run={run} /> : null}
    {action.isError ? <ActionFeedback state="submit-error" description={studyError(action.error, '暂未确认操作结果，请核对卡片状态后重试。')} /> : null}

    {confirm && run && !pending ? <div className="ir-confirm" role="group" aria-label={confirm === 'approve' ? '核对并批准' : '确认开始旧版'}
      onKeyDown={event => { if (event.key === 'Escape') dismissConfirmation() }}>
      <p><strong>{confirm === 'approve' ? `批准方案 ${version.revision}` : `按已批准的方案 ${version.revision} 开始`}</strong></p>
      <p>{confirm === 'approve' ? `将绑定当前命令、固定参数和来源。环境预检最多 ${run.preflight_seconds} 秒，CPU 执行最多 ${run.command_seconds} 秒。` : '继续使用此方案的原参数和代码快照。'}</p>
      <div className="ir-actions"><button ref={confirmFocus} type="button" className="m3-btn m3-btn--filled" onClick={() => change(confirm)}>{confirm === 'approve' ? '确认批准' : '开始此版本'}</button>
        <button type="button" className="m3-btn m3-btn--text" onClick={dismissConfirmation}>取消</button></div>
    </div> : null}
    {!editing && run?.status === 'awaiting_approval' ? <p className="ir-limitation">
      批准本方案将固定以上方法、参数和来源。CPU 环境检查最多 {run.preflight_seconds} 秒，实验最多 {run.command_seconds} 秒。批准后由你点击开始。
    </p> : null}
    {!archived && !editing && !confirm ? <div className="ir-actions ir-card-actions">
      {!run && version.revision === experiment.revision && !blockers.length ? <button type="button" disabled={pending} className="m3-btn m3-btn--filled"
        onClick={() => action.mutate({ type: 'prepare', id: experiment.id, revision: version.revision })}><Code2 size={15} /> 准备执行方案</button> : null}
      {run?.status === 'awaiting_approval' && !run.blockers.length ? <button ref={actionTrigger} type="button" disabled={pending || limitReached} className="m3-btn m3-btn--filled"
        onClick={() => stale || version.revision !== experiment.revision ? setConfirm('approve') : change('approve')}><Check size={16} /> 批准方案</button> : null}
      {run?.status === 'approved' ? <button ref={actionTrigger} type="button" disabled={pending || limitReached} className="m3-btn m3-btn--filled"
        onClick={() => stale || version.revision !== experiment.revision ? setConfirm('start') : change('start')}><Play size={16} /> 开始实验</button> : null}
      {run?.can_recover && !run.result ? <button type="button" disabled={pending || limitReached} className="m3-btn m3-btn--tonal" onClick={() => change('recover')}>
        <ArrowRight size={15} /> 生成恢复方案</button> : null}
      {busy && run ? <Link className="m3-btn m3-btn--outlined" to={routePaths.repro.run(run.id)}>查看运行 <ArrowUpRight size={14} /></Link> : null}
      {run?.can_cancel ? <button type="button" disabled={pending} className="m3-btn m3-btn--text ir-stop-action" onClick={() => change('cancel')}><Square size={14} /> 停止运行</button> : null}
      {canEdit && !run?.result && !busy ? <button type="button" disabled={pending} className={`m3-btn ${!run && blockers.length ? 'm3-btn--filled' : 'm3-btn--outlined'}`}
        onClick={() => revise()}><Pencil size={15} /> {!run && blockers.length ? '补充实验条件' : '修改方案'}</button> : null}
      {onAsk && !run?.result && !busy ? <button type="button" className="m3-btn m3-btn--tonal" disabled={askDisabled || pending} onClick={() => onAsk(
        [
          '本轮先讨论方案，不修改提案。',
          '请用新手能听懂的话解释比较对象、参数取舍和跑完先看哪项结果，最后可以问我一个具体的判断问题。',
          `方案「${version.spec.title}」第 ${version.revision} 版。${version.spec.question}`,
          `比较 ${selectTitle(version.spec.baseline)} 和 ${selectTitle(version.spec.method)}。`,
          ...Object.entries(version.review.settings).map(([key, value]) => `${version.review.settings_labels[key] ?? key}：${value}`),
          version.spec.rationale,
        ].filter(Boolean).join('\n'),
      )}>讨论这份方案</button> : null}
    </div> : null}
    {!editing ? <details key={version.revision} className="ir-study-review">
      <summary className="m3-btn m3-btn--outlined"><ClipboardList size={16} /> {run ? '审阅执行方案' : '查看评估条件'} <ChevronDown size={15} /></summary>
      <div className="ir-study-review-body"><ResearchPlanDetails version={version} run={run} /><PreparedCode version={version} /></div>
    </details> : null}
    {pending ? <p className="ir-muted" role="status">正在处理…</p> : null}
    {limitReached && (status === 'approved' || status === 'awaiting_approval') ? <p className="ir-muted">本研究的运行预算已用完。</p> : null}
  </article>
}
