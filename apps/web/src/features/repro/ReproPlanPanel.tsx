import { type ReproRun, useApproveReproPlan, useExecuteRepro, useReviseReproEnvironment } from '@/api/repro'

export function ReproPlanPanel({ run, onRevised }: { run: ReproRun; onRevised?: (next: ReproRun) => void }) {
  const approve = useApproveReproPlan()
  const execute = useExecuteRepro()
  const revise = useReviseReproEnvironment()
  const plan = run.plan
  if (!plan) return null
  const decision = { id: run.id, input: { plan_version: plan.version, plan_hash: plan.hash } }
  return (
    <section className="m3-panel m-4 space-y-3" aria-label="复现计划" data-testid="repro-plan">
      <h2 className="font-semibold">复现计划 · 第 {plan.version} 版</h2>
      <p>{plan.target?.description ?? '分析仓库和环境，逐步验证可以运行的示例。未固定验收目标时只报告局部验证。'}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm break-all">
        <dt>来源快照</dt><dd>{plan.source_manifest_hash?.slice(0, 12) ?? '—'}{plan.source_commit ? ` · 提交 ${plan.source_commit.slice(0, 12)}` : ''}</dd>
        <dt>执行环境</dt><dd>{plan.environment?.os?.system ?? '—'} · Python {plan.environment?.python?.version ?? '未找到兼容解释器'}</dd>
        {plan.environment?.profile?.id ? <><dt>支持配置</dt><dd>{plan.environment.profile.id}</dd></> : null}
        <dt>依赖检查</dt><dd>{plan.environment?.dependencies?.resolution_status === 'declared_conflict' ? '发现声明冲突' : '仅完成静态预检；安装可行性尚未验证'}</dd>
        <dt>模型预算</dt><dd>{typeof plan.authorization.model_cost_limit_usd_per_round === 'number' ? `每轮估算上限 $${plan.authorization.model_cost_limit_usd_per_round}` : '按本次运行预算限制'}</dd>
      </dl>
      {plan.target ? (
        <div className="space-y-2">
          <p className="repro-muted">依据：{plan.target.source_ref}</p>
          <pre className="repro-term repro-plan-command">{plan.target.argv ? JSON.stringify(plan.target.argv, null, 2) : plan.target.cmd}</pre>
          <p className="repro-muted">工作目录：{plan.target.cwd || '.'} · 预期退出码：{plan.target.expected_exit_code ?? 0}{plan.target.setting ? ` · 实验设置：${plan.target.setting}` : ''}</p>
          {plan.target.metrics?.length ? <ul className="list-disc pl-5">{plan.target.metrics.map((m) => (
            <li key={m.name}>{m.name}：{m.value}{m.unit === 'percent' ? '%' : ''}，容差 {m.tolerance ?? 0}</li>
          ))}</ul> : null}
          {plan.target.stdout_regex ? <p className="repro-muted break-all">输出检查：<code>{plan.target.stdout_regex}</code></p> : null}
        </div>
      ) : null}
      <p className="repro-muted">批准后仍需点击开始执行。额外命令、依赖安装和资源下载按需单独请求许可。</p>
      {plan.blockers?.length ? <ul className="text-m3-error list-disc pl-5">{plan.blockers.map((b) => <li key={b}>{b}</li>)}</ul> : null}
      {plan.environment?.unsupported?.map((item) => <p key={item} className="text-sm text-m3-on-surface-variant">待核查：{item}</p>)}
      {plan.environment?.dependencies?.unresolved?.length ? <p className="text-sm text-m3-on-surface-variant">有 {plan.environment.dependencies.unresolved.length} 项依赖声明未解析；执行前仍需核查。</p> : null}
      {plan.limitations?.map((item) => <p key={item} className="repro-muted">{item}</p>)}
      {run.status === 'interrupted' ? <p role="status">运行已中断；历史证据仍可查看。未确认完成的命令不会自动重跑。</p> : null}
      {!run.readonly && run.status === 'awaiting_approval' ? (
        <button className="m3-btn m3-btn--filled" disabled={approve.isPending || !!plan.blockers?.length}
          onClick={() => approve.mutate(decision)}>批准此计划</button>
      ) : null}
      {!run.readonly && run.status === 'approved' ? (
        <button className="m3-btn m3-btn--filled" disabled={execute.isPending}
          onClick={() => execute.mutate(decision)}>开始执行</button>
      ) : null}
      {run.can_revise_environment ? (
        <div className="space-y-2">
          <p className="repro-muted">工作区已有虚拟环境。可以基于它生成新版计划，重新批准后再执行；本次记录会保留。</p>
          <button className="m3-btn m3-btn--tonal" disabled={revise.isPending}
            onClick={() => revise.mutate(decision, { onSuccess: onRevised })}>使用工作区环境生成新版计划</button>
        </div>
      ) : null}
      {approve.error || execute.error || revise.error ? <p role="alert" className="repro-err">操作未完成，请刷新计划核对状态后重试。</p> : null}
    </section>
  )
}
