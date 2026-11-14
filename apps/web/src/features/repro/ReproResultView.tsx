import { AlertTriangle, ArrowRight, FileText, Stethoscope, Wrench } from 'lucide-react'
import { reproBundleUrl, type ReproRun } from '@/api/repro'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { CATEGORY_ZH, logLineId } from './reproView'

function metricUnit(unit?: string) {
  if (unit === 'percent') return '%'
  if (unit === 'number') return '数值'
  return unit ?? '—'
}

function ResultDetails({ run }: { run: ReproRun }) {
  const diag = [...(run.diagnoses ?? [])].filter((d) => !(d.category === 'unknown' && d.confidence < 0.3)).reverse().slice(0, 4)
  const targetMetrics = run.target_metrics ?? []
  const metrics = targetMetrics.length ? targetMetrics : run.comparison?.rows ?? []
  const target = run.verification_target ?? run.plan?.target
  const verifiedStep = run.verification?.step_id
  const evidenceLost = Boolean(verifiedStep && run.unavailable_evidence?.includes(verifiedStep))
  const historicalBoundary = Boolean(run.readonly || run.unavailable_evidence?.length)
  const verified = run.verification?.target_verified && !evidenceLost && Boolean(verifiedStep)
    && ['readme_example', 'test_suite'].includes(run.verification.kind ?? '')
  const conclusion = verified ? run.verification?.kind === 'test_suite' ? '目标测试已验证' : '示例已验证'
    : evidenceLost ? '历史验证证据不可用' : run.verdict === 'partially_reproduced' ? '部分验证' : '未验证'
  const env = run.env as { os?: { name?: string; system?: string }; gpu_summary?: string; python?: { version: string }[]; disk_free_gb?: number; memory_gb?: number } | undefined
  return (
    <aside className="repro-side repro-result-layout" aria-label="验证与诊断">
      <div className="repro-result-primary">
        <section className="repro-panel repro-result-summary" aria-label="验证结论与范围" data-testid="repro-verdict" data-verdict={run.verdict}>
          <h3>验收结论</h3>
          <p className="repro-verdict">{run.readonly && verified ? `历史结论：${conclusion}` : conclusion}</p>
          {run.verdict === 'partially_reproduced' && conclusion !== '部分验证' ? <p>整体结论：部分验证</p> : null}
          {run.verdict === 'not_reproduced' ? <p>整体结论：未复现</p> : null}
          {run.verdict === 'diagnosed' ? <p>整体结论：已诊断，未代表复现通过</p> : null}
          {historicalBoundary ? <section className="repro-evidence-boundary" aria-label="历史与证据边界">
            <p role="status">{run.unavailable_evidence?.length ? '历史结论已保留；缺失证据对应的数值不能作为当前实测依据。' : '这是历史记录，数值不代表当前环境的实测结果。'}</p>
            <details><summary>查看证据说明</summary>
              {run.unavailable_evidence?.length ? <p>{run.evidence_notice ?? '部分证据文件已不可用，无法重新核查；保留当时的结论与日志索引。'}</p> : null}
              <p>历史报告可读；不自动恢复旧进程或重跑命令。</p>
            </details>
          </section> : <p className="repro-muted">{run.status === 'done' ? '本次运行已结束。' : ''}流程结束、程序退出 0 均不代表完整目标已验证。</p>}
          {run.verdict === 'blocked' ? <p className="repro-result-notice">整体结论：受阻，仍有未完成范围。</p> : null}
          <p className="repro-muted">{target
            ? `验收范围：${target.description}。`
            : '尚未固定验收目标，本次只记录局部验证。'}</p>
          {run.verification?.reason ? <p className="repro-muted">{run.verification.reason}</p> : null}
          {target?.setting ? <p>验证条件：{target.setting}</p> : null}
          {target ? <details className="repro-command-disclosure"><summary>验收命令与来源</summary><pre className="repro-term">{target.argv ? JSON.stringify(target.argv) : target.cmd}</pre><p>{target.source_ref}</p></details> : null}
          {verifiedStep ? <a className="m3-btn m3-btn--tonal repro-verification-link" href={`#repro-step-${verifiedStep}`}>查看验收步骤<ArrowRight size={18} aria-hidden="true" /></a> : null}
          {metrics.length ? (
            <div className="repro-metric-scroll" role="region" aria-label="指标与证据" tabIndex={0}>
            <table className="repro-cmp">
              <thead><tr><th>指标</th><th>{targetMetrics.length ? '预期值' : '参考值'}</th><th>{run.readonly ? '历史记录值' : '实测值'}</th><th>单位</th><th>步骤</th></tr></thead>
              <tbody>
                {metrics.map((r) => {
                  const evidence = r.evidence && !run.unavailable_evidence?.includes(r.evidence.step_id) ? r.evidence : null
                  const actualUnit = evidence?.unit
                  return <tr key={r.metric}><td>{r.metric}</td><td>{r.paper ?? '未获得'}</td>
                    <td>{evidence && r.ours != null ? r.ours : '未获得'}</td><td>{metricUnit(r.unit)}{actualUnit && actualUnit !== r.unit ? `（实测 ${metricUnit(actualUnit)}）` : ''}</td>
                    <td>{evidence ? <a href={`#${logLineId(evidence.step_id, evidence.stream, evidence.line)}`} data-repro-step={evidence.step_id} data-repro-stream={evidence.stream} data-repro-line={evidence.line}>日志第 {evidence.line} 行</a> : '未获得'}</td>
                  </tr>
                })}
              </tbody>
            </table>
            </div>
          ) : null}
        </section>
        {run.summary ? <section className="repro-result-narrative" aria-label="本次验证说明"><h3>本次验证说明</h3><p>{run.summary}</p></section> : null}
        {run.report_md ? <section className="repro-report mo-markdown" data-testid="repro-report"><h2><FileText aria-hidden />复现报告</h2>
          <SafeMarkdown markdown={run.report_md} /></section> : null}
        {run.report_md ? <a className="m3-btn m3-btn--outlined repro-bundle-link" href={reproBundleUrl(run.id)} download>下载复现资料包</a> : null}
      </div>
      <div className="repro-result-context">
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
      </div>
    </aside>
  )
}

export function ReproResultView({ run }: { run: ReproRun }) {
  return <div className="repro-result-view">
    {!run.verdict && !run.report_md ? <p className="repro-result-notice">尚无验证结论。可在运行记录中查看已发生的步骤。</p> : null}
    <ResultDetails run={run} />
  </div>
}

