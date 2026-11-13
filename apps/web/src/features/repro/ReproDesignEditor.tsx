import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { MOError } from '@/api/client'
import { getReproRequestReceipt, type ReproDesignRevision, type ReproRun, useReviseReproDesign } from '@/api/repro'
import { routePaths } from '@/app/routePaths'
import type { ExperimentDesign } from '@/types/experimentDesign'
import { useReproHistoryHref } from './reproHistoryNavigation'

const numbers = [
  ['total_samples', '总样本数', 1], ['held_out_samples', '留出样本数', 0],
  ['returned_k', '返回对象数量', 1], ['truth_k', '真值对象数量', 1],
] as const
const scopes = [['candidate_scope', '候选库范围'], ['truth_scope', '真值范围']] as const
const choices = [['disjoint_query_base', '查询集与底库是否互斥'], ['claimed_single_factor', '是否声明单变量实验']] as const
const evidenceFields = [['objective', '实验目标'], ...numbers.map(([key, label]) => [key, label]),
  ...scopes, ...choices, ['planned_base_sizes', '计划底库规模'], ['evaluation_goal', '评价目标'], ['varied_factors', '变化因素']] as const

export function ReproDesignEditor({ run, onRefresh }: { run: ReproRun; onRefresh?: () => Promise<unknown> }) {
  const historyHref = useReproHistoryHref()
  const mutation = useReviseReproDesign()
  const [design, setDesign] = useState<ExperimentDesign>(() => ({ objective: '', ...run.plan?.experiment_design }))
  const [sizes, setSizes] = useState(() => run.plan?.experiment_design?.planned_base_sizes?.join(', ') ?? '')
  const [factors, setFactors] = useState(() => run.plan?.experiment_design?.varied_factors?.join('\n') ?? '')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [checked, setChecked] = useState(false)
  const [unknown, setUnknown] = useState(false)
  const [nextId, setNextId] = useState<string>()
  const pending = useRef<{ id: string; input: ReproDesignRevision } | null>(null)
  const [binding, setBinding] = useState({ version: run.plan!.version, hash: run.plan!.hash })
  const stale = binding.hash !== run.plan!.hash
  const stillAllowed = run.allowed_actions?.includes('revise_design') === true

  async function send(retry = false) {
    if (busy || nextId || stale || !stillAllowed || (unknown && !retry)) return
    if (!retry) {
      const values = sizes.trim() ? sizes.split(/[,，\s]+/).map(Number) : []
      const variedFactors = factors.split('\n').map((v) => v.trim()).filter(Boolean)
      if (!design.objective.trim() || values.some((n) => !Number.isSafeInteger(n) || n < 1) || values.length > 12) {
        setMessage('请填写实验目标；底库规模使用最多 12 个正整数，以逗号分隔。')
        return
      }
      if (variedFactors.length > 12 || variedFactors.some((value) => value.length > 200)) {
        setMessage('变化因素最多 12 项，每项最多 200 字。')
        return
      }
      pending.current = { id: run.id, input: { plan_version: binding.version,
        plan_hash: binding.hash, request_id: crypto.randomUUID(),
        experiment_design: { ...design, objective: design.objective.trim(), planned_base_sizes: values,
          varied_factors: variedFactors } } }
    }
    if (!pending.current) return
    setBusy(true)
    setMessage('')
    setChecked(false)
    try {
      const next = await mutation.mutateAsync(pending.current)
      if (!next?.id || next.id === run.id) throw new Error('unconfirmed')
      setNextId(next.id)
      setUnknown(false)
    } catch (error) {
      // Route validation rejects before service admission; corrected input needs a new identity.
      if (!retry && error instanceof MOError && error.status === 422) {
        pending.current = null
        setUnknown(false)
        setMessage('字段未通过校验，本地修改已保留。请修正条件或依据后重新提交。')
        return
      }
      // Transport/server/conflict errors may follow acceptance; preserve the immutable request.
      setUnknown(true)
      setMessage(error instanceof MOError && error.status === 409
        ? '计划版本或请求内容冲突。本地修改已保留，请先核对修订结果和当前计划。'
        : '修订提交未确认，本地修改已保留。请先核对修订结果。')
    } finally { setBusy(false) }
  }

  async function check() {
    if (!pending.current || busy) return
    setBusy(true)
    try {
      const result = await getReproRequestReceipt(pending.current.id, pending.current.input.request_id)
      if (result.receipt?.action === 'revise_design' && result.receipt.source_run_id === run.id) {
        setNextId(result.receipt.run_id)
        setUnknown(false)
      } else {
        setChecked(true)
        setMessage('尚未查到接收记录。可重试原请求；当前新修改会保留。')
      }
    } catch { setMessage('读取失败，修订结果仍待核对。本地修改已保留。') }
    finally { setBusy(false) }
  }

  return <form className="space-y-4" aria-label="修订实验设计" onSubmit={(event) => { event.preventDefault(); void send() }}>
    <p className="text-sm text-m3-on-surface-variant">只填写已确认的条件；未知项可以留空。修订保留原尝试，新计划仍需批准，再显式开始执行。</p>
    {run.required_inputs?.filter((input) => input.action === 'revise_design').map((input) =>
      <p key={`${input.field}:${input.reason}`} className="text-sm text-m3-error">{input.reason}</p>)}
    <label className="block">实验目标<textarea className="repro-qinput" maxLength={500} required value={design.objective}
      onChange={(event) => setDesign({ ...design, objective: event.target.value })} /></label>
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
      {numbers.map(([key, label, min]) => <label className="block" key={key}>{label}<input className="repro-qinput" type="number" min={min} step={1}
        value={design[key] ?? ''} onChange={(event) => setDesign({ ...design, [key]: event.target.value === '' ? null : Number(event.target.value) })} /></label>)}
      {scopes.map(([key, label]) => <label className="block" key={key}>{label}<input className="repro-qinput" maxLength={500}
        value={design[key] ?? ''} onChange={(event) => setDesign({ ...design, [key]: event.target.value || null })} /></label>)}
      {choices.map(([key, label]) => <label className="block" key={key}>{label}<select className="repro-qinput" value={design[key] == null ? '' : String(design[key])}
        onChange={(event) => setDesign({ ...design, [key]: event.target.value === '' ? null : event.target.value === 'true' })}>
        <option value="">尚未确认</option><option value="true">是</option><option value="false">否</option></select></label>)}
    </div>
    <label className="block">评价目标<select className="repro-qinput" value={design.evaluation_goal ?? 'other'}
      onChange={(event) => setDesign({ ...design, evaluation_goal: event.target.value as ExperimentDesign['evaluation_goal'] })}>
      <option value="other">其他或尚未确定</option><option value="same_corpus_accuracy">同库准确性</option><option value="corpus_coverage">数据覆盖率</option>
    </select></label>
    <label className="block">计划底库规模（逗号分隔）<input className="repro-qinput" value={sizes} onChange={(event) => setSizes(event.target.value)} /></label>
    <label className="block">变化因素（每行一项）<textarea className="repro-qinput" value={factors} onChange={(event) => setFactors(event.target.value)} /></label>
    <details><summary>条件依据（来源文件与行号）</summary><p className="text-sm text-m3-on-surface-variant">例如 README.md:10-12。依据由服务端重新核对，不会因填写而自动成为已验证事实。</p>
      <div className="space-y-3">{evidenceFields.map(([key, label]) => <label className="block" key={key}>{label}的依据<input className="repro-qinput"
        value={design.evidence_refs?.[key]?.join('; ') ?? ''} onChange={(event) => setDesign({ ...design, evidence_refs: {
          ...design.evidence_refs, [key]: event.target.value.split(';').map((v) => v.trim()).filter(Boolean),
        } })} /></label>)}</div>
    </details>
    {stale ? <p role="alert">服务端已有新版计划，本地修改已保留。请比较条件后在当前计划中重新修订。</p> : null}
    {stale ? <details><summary>比较当前服务端条件</summary><dl className="space-y-2">
      <div><dt>计划版本</dt><dd>{run.plan!.version}</dd></div>
      <div><dt>实验目标</dt><dd>{run.plan?.experiment_design?.objective ?? '尚未填写'}</dd></div>
      {numbers.map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{run.plan?.experiment_design?.[key] ?? '尚未确认'}</dd></div>)}
      {scopes.map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{run.plan?.experiment_design?.[key] ?? '尚未确认'}</dd></div>)}
      {choices.map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{run.plan?.experiment_design?.[key] == null ? '尚未确认' : run.plan.experiment_design[key] ? '是' : '否'}</dd></div>)}
      <div><dt>评价目标</dt><dd>{{ same_corpus_accuracy: '同库准确性', corpus_coverage: '数据覆盖率', other: '其他或尚未确定' }[run.plan?.experiment_design?.evaluation_goal ?? 'other']}</dd></div>
      <div><dt>计划底库规模</dt><dd>{run.plan?.experiment_design?.planned_base_sizes?.join('、') || '尚未填写'}</dd></div>
      <div><dt>变化因素</dt><dd>{run.plan?.experiment_design?.varied_factors?.join('、') || '尚未填写'}</dd></div>
      {evidenceFields.filter(([key]) => run.plan?.experiment_design?.evidence_refs?.[key]?.length).map(([key, label]) =>
        <div key={`evidence-${key}`}><dt>{label}的依据</dt><dd>{run.plan?.experiment_design?.evidence_refs?.[key]?.join('；')}</dd></div>)}
    </dl></details> : null}
    {(message || stale) && onRefresh ? <button className="m3-btn m3-btn--outlined" type="button" disabled={busy}
      onClick={() => { setBusy(true); void onRefresh().then(() => setMessage('已载入当前计划，本地修改保持不变。'),
        () => setMessage('当前计划读取失败，本地修改已保留。')).finally(() => setBusy(false)) }}>载入当前计划（保留草稿）</button> : null}
    {stale && checked && stillAllowed ? <button className="m3-btn m3-btn--outlined" type="button" disabled={busy} onClick={() => {
      setBinding({ version: run.plan!.version, hash: run.plan!.hash }); pending.current = null;
      setUnknown(false); setChecked(false); setMessage('已选用当前版本，请核对保留的草稿后生成修订计划。')
    }}>使用当前版本修订保留的草稿</button> : null}
    {!stillAllowed ? <p role="status">当前尝试已不允许修订；本地修改仍保留，请查看服务端的新尝试或等待运行停止。</p> : null}
    {message ? <p role="alert">{message}</p> : null}
    {nextId ? <Link className="m3-btn m3-btn--tonal" to={routePaths.repro.run(nextId)} state={{ reproHistoryHref: historyHref }}>打开新尝试并审阅计划</Link> : <>
      <button className="m3-btn m3-btn--tonal" type="submit" disabled={busy || unknown || stale || !stillAllowed}>生成修订计划</button>
      {unknown ? <button className="m3-btn m3-btn--outlined" type="button" disabled={busy} onClick={() => void check()}>核对修订结果</button> : null}
      {unknown && checked ? <button className="m3-btn m3-btn--outlined" type="button" disabled={busy || stale || !stillAllowed} onClick={() => void send(true)}>重试原请求</button> : null}
    </>}
  </form>
}
