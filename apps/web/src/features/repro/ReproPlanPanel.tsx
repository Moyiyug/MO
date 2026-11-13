import { Link } from 'react-router-dom'
import { useState } from 'react'

import { MOError } from '@/api/client'
import { type ReproRun, useApproveReproPlan, useExecuteRepro, useRecoverRepro, useReviseReproEnvironment } from '@/api/repro'
import { routePaths } from '@/app/routePaths'
import { ExperimentReviewPanel } from '@/components/ExperimentReviewPanel'

import { commandSummary, fmtDuration, REPRO_ACTION_ERROR } from './reproView'
import { ReproDesignEditor } from './ReproDesignEditor'
import { useReproHistoryHref } from './reproHistoryNavigation'

const GPU_SUPPORT = {
  cpu_supported: '文档明确支持 CPU', gpu_required: '文档明确要求 GPU',
  conflicting: '文档与依赖声明冲突，待核对', unknown: '尚未确认 GPU 要求',
}

export function ReproPlanPanel({ run, onRevised, onRefresh }: {
  run: ReproRun
  onRevised?: (next: ReproRun) => void
  onRefresh?: () => Promise<unknown>
}) {
  const reproHistoryHref = useReproHistoryHref()
  const approve = useApproveReproPlan()
  const execute = useExecuteRepro()
  const revise = useReviseReproEnvironment()
  const recover = useRecoverRepro()
  const [refresh, setRefresh] = useState<{ error: unknown; phase: 'checking' | 'checked' | 'failed' }>()
  const [editing, setEditing] = useState(false)
  const plan = run.plan
  if (!plan) return null
  const decision = { id: run.id, input: { plan_version: plan.version, plan_hash: plan.hash } }
  const review = plan.experiment_review
  const gpuSupport = plan.environment?.dependencies?.gpu_support
  const designBlocksApproval = review?.status === 'blocked' && (run.mode !== 'diagnose' || !!plan.target)
  const error = approve.error || execute.error || revise.error || recover.error
  const conflict = error instanceof MOError && error.status === 409
  const checked = refresh?.error === error && refresh?.phase === 'checked'
  const checking = refresh?.phase === 'checking'
  const conflictPending = conflict && !checked
  const allowed = (action: NonNullable<ReproRun['allowed_actions']>[number], legacy: boolean) =>
    run.allowed_actions ? run.allowed_actions.includes(action) : legacy
  const folded = ['approved', 'running', 'done', 'stale', 'interrupted', 'cancelled'].includes(run.status) || !!run.readonly
  const canDesign = allowed('revise_design', false)

  async function checkPlan() {
    if (!onRefresh) return
    setRefresh({ error, phase: 'checking' })
    try {
      await onRefresh()
      setRefresh({ error, phase: 'checked' })
    } catch {
      setRefresh({ error, phase: 'failed' })
    }
  }
  return (
    <section className="repro-plan-card" aria-label="复现计划" data-testid="repro-plan">
      <details className="repro-plan-disclosure" open={!folded}>
      <summary>{run.status === 'approved' ? '已批准计划' : folded ? '查看本次计划' : '复现计划'} · 第 {plan.version} 版</summary>
      <div className="repro-plan-groups">
      <section className="repro-plan-group"><h3>目标</h3>
      <p>{plan.target?.description ?? '分析仓库和环境，逐步验证可以运行的示例。未固定验收目标时只报告局部验证。'}</p>
      <ExperimentReviewPanel review={review} />
      <h4 className="font-medium">目标验证</h4>
      {plan.target ? (
        <div className="space-y-2">
          <p className="repro-muted">依据：{plan.target.source_ref}</p>
          <details>
            <summary className="break-all"><code>{commandSummary(plan.target.cmd ?? '', plan.target.argv)}</code></summary>
            <pre className="repro-term repro-plan-command">{plan.target.argv ? JSON.stringify(plan.target.argv, null, 2) : plan.target.cmd}</pre>
          </details>
          <p className="repro-muted">工作目录：{plan.target.cwd || '.'} · 预期退出码：{plan.target.expected_exit_code ?? 0}{plan.target.setting ? ` · 实验设置：${plan.target.setting}` : ''}</p>
          {plan.target.metrics?.length ? <ul className="list-disc pl-5">{plan.target.metrics.map((m) => (
            <li key={m.name}>{m.name}：{m.value}{m.unit === 'percent' ? '%' : ''}，容差 {m.tolerance ?? 0}</li>
          ))}</ul> : null}
          {plan.target.stdout_regex ? <p className="repro-muted break-all">输出检查：<code>{plan.target.stdout_regex}</code></p> : null}
        </div>
      ) : <p className="repro-muted">未固定命令级验收目标</p>}
      </section>
      <section className="repro-plan-group"><h3>环境</h3>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm break-all">
        <dt>来源快照</dt><dd>{plan.source_manifest_hash?.slice(0, 12) ?? '—'}{plan.source_commit ? ` · 提交 ${plan.source_commit.slice(0, 12)}` : ''}</dd>
        <dt>执行环境</dt><dd>{plan.environment?.os?.system ?? '—'} · Python {plan.environment?.python?.version ?? '未找到兼容解释器'}</dd>
        {plan.environment?.workspace_venv ? <><dt>工作区虚拟环境</dt><dd>已静态核对指纹，批准后验证解释器与依赖</dd></> : null}
        {gpuSupport ? <><dt>硬件条件</dt><dd>{GPU_SUPPORT[gpuSupport]}</dd></> : null}
        {plan.environment?.profile?.id ? <><dt>支持配置</dt><dd>{plan.environment.profile.id}</dd></> : null}
        <dt>依赖检查</dt><dd>{plan.environment?.dependency_verification ? '现有依赖通过了导入和版本检查'
          : plan.environment?.dependencies?.resolution_status === 'declared_conflict' ? '发现声明冲突' : '静态预检已完成，安装仍待验证'}</dd>
        <dt>模型预算</dt><dd>{typeof plan.authorization.model_cost_limit_usd_per_round === 'number' ? `每轮估算上限 $${plan.authorization.model_cost_limit_usd_per_round}` : '按本次运行预算限制'}</dd>
      </dl>
      </section>
      <section className="repro-plan-group"><h3>授权</h3>
      {plan.scope ? <p>{plan.scope}</p> : null}
      {plan.authorization.agent_scope ? <p>{plan.authorization.agent_scope === 'read-only' ? '仅分析与读取仓库内容。' : plan.authorization.agent_scope === 'workspace-write' ? '可在本次工作区内写入文件。' : '具体操作范围见完整授权说明。'}</p> : null}
      <details className="repro-authorization-details"><summary>查看完整授权范围</summary>
        <pre className="repro-term">{JSON.stringify(plan.authorization, null, 2)}</pre>
      </details>
      <p className="repro-muted">批准后仍需点击开始执行。额外命令、依赖安装和资源下载按需单独请求许可。</p>
      </section>
      <section className="repro-plan-group repro-plan-limitations"><h3>限制</h3>
      {plan.blockers?.length ? <ul className="text-m3-error list-disc pl-5">{plan.blockers.map((b) => <li key={b}>{b}</li>)}</ul> : null}
      {designBlocksApproval || review?.status === 'needs_information' ? (
        <p className="repro-muted">{canDesign ? '请核对实验条件与来源，通过下方字段修订生成新计划。' : '请先核对实验条件与来源。当前详情无法直接修改实验设计或补齐设计条件。'}</p>
      ) : null}
      {plan.blockers?.length && !allowed('revise_environment', !!run.can_revise_environment) && !allowed('recover', !!run.can_recover) ? (
        <p className="repro-muted">此计划当前没有可用的环境修订或恢复操作。请核对上述阻断条件。</p>
      ) : null}
      {plan.environment?.unsupported?.map((item) => <p key={item} className="text-sm text-m3-on-surface-variant">待核查：{item}</p>)}
      {plan.environment?.dependencies?.unresolved?.length ? <p className="text-sm text-m3-on-surface-variant">有 {plan.environment.dependencies.unresolved.length} 项依赖声明未解析；执行前仍需核查。</p> : null}
      {plan.limitations?.map((item) => <p key={item} className="repro-muted">{item}</p>)}
      {plan.recovery ? <div className="repro-muted">
        <p>{plan.recovery.reason}</p>
        <p>历史尝试{plan.recovery.previous_active_s != null ? ` · 轮次累计 ${fmtDuration(plan.recovery.previous_active_s)}` : ''}
          {plan.recovery.previous_requests != null ? ` · ${plan.recovery.previous_requests} 次模型请求` : ''}
          {plan.recovery.previous_cost_usd != null ? ` · 估算 $${plan.recovery.previous_cost_usd.toFixed(4)}` : ''}</p>
      </div> : null}
      {plan.previous_run_id ? <Link className="text-m3-primary" to={routePaths.repro.run(plan.previous_run_id)} state={{ reproHistoryHref }}>查看上一尝试</Link> : null}
      {run.recovery_candidate_id ? <Link className="text-m3-primary" to={routePaths.repro.run(run.recovery_candidate_id)} state={{ reproHistoryHref }}>查看恢复尝试</Link> : null}
      {run.status === 'interrupted' ? <p role="status">运行已中断；历史证据仍可查看。未确认完成的命令不会自动重跑。</p> : null}
      </section>
      </div>
      </details>
      <div className="repro-plan-actions">
      {allowed('approve_plan', !run.readonly && run.status === 'awaiting_approval') ? (
        <button className="m3-btn m3-btn--filled" disabled={approve.isPending || !!plan.blockers?.length || designBlocksApproval || conflictPending}
          onClick={() => approve.mutate(decision)}>批准此计划</button>
      ) : null}
      {allowed('execute', !run.readonly && run.status === 'approved') ? (
        <button className="m3-btn m3-btn--filled" disabled={execute.isPending || conflictPending}
          onClick={() => execute.mutate(decision)}>开始执行</button>
      ) : null}
      {allowed('revise_environment', !!run.can_revise_environment) ? (
        <div className="space-y-2">
          <p className="repro-muted">工作区已有虚拟环境。可以基于它生成新版计划，重新批准后再执行；本次记录会保留。</p>
          <button className="m3-btn m3-btn--tonal" disabled={revise.isPending || conflictPending}
            onClick={() => revise.mutate(decision, { onSuccess: onRevised })}>使用工作区环境生成新版计划</button>
        </div>
      ) : null}
      {allowed('recover', !!run.can_recover) ? (
        <button className="m3-btn m3-btn--tonal" disabled={recover.isPending || conflictPending}
          onClick={() => recover.mutate(decision, { onSuccess: onRevised })}>生成恢复计划</button>
      ) : null}
      {canDesign && !editing ? <button type="button" className="m3-btn m3-btn--tonal" onClick={() => setEditing(true)}>修订实验条件</button> : null}
      {editing ? <ReproDesignEditor run={run} onRefresh={onRefresh} /> : null}
      {run.revision_candidate_id ? <Link className="text-m3-primary" to={routePaths.repro.run(run.revision_candidate_id)} state={{ reproHistoryHref }}>查看设计修订尝试</Link> : null}
      {error ? <p role="alert" className="repro-err">
        {(error instanceof MOError && REPRO_ACTION_ERROR[error.errorCode]) ||
          (conflict ? '计划版本或运行状态已变化。请载入当前计划并重新核对。' : '操作未完成，请刷新计划核对状态后重试。')}
      </p> : null}
      {error && onRefresh ? <button type="button" className="m3-btn m3-btn--outlined" disabled={checking}
        onClick={() => void checkPlan()}>{checking ? '正在读取…' : '载入当前计划'}</button> : null}
      {error && checked ? <p role="status">已载入服务端计划。请重新核对当前版本和可用操作。</p> : null}
      {error && refresh?.error === error && refresh.phase === 'failed' ? <p role="alert">计划读取失败，状态暂未同步。</p> : null}
      </div>
    </section>
  )
}
