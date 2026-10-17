import { useState } from 'react'

import type { CanonicalReportSectionKey, MechanismStep, ReportEvidenceIndexItem } from '@/types'

import { ReportEvidenceLink } from '../components/ReportEvidenceLink'
import { locationLabel, stepAnchor } from './mechanismModel'
import { inlineCode } from './inlineCode'
import { isMeaningfulParam } from './mechanismModel'

const STATUS_MARK = { confirmed: '●', unconfirmed: '◌', template: '○' } as const
const STATUS_TEXT = { confirmed: '已确认', unconfirmed: '未确认', template: '仅定位' } as const
const UNCONFIRMED_HINT = '按名称推断：虚函数/工厂，运行时可能走其它实现'

export function StepCard({ step, number, paperLink, evidenceById, taskId, reportVersion, section }: {
  step: MechanismStep
  /** The figure row this card belongs to, so the badge matches the figure (row 2 → 2). */
  number?: number
  paperLink?: { title: string; quote: string; anchorId: string }
  evidenceById?: Map<string, ReportEvidenceIndexItem>
  taskId?: string
  reportVersion?: number
  section?: CanonicalReportSectionKey
}) {
  const [open, setOpen] = useState(false)
  const evidenceId = step.evidence_ids[0]
  const evidence = evidenceId ? evidenceById?.get(evidenceId) : undefined
  const excerpt = (evidence?.excerpt ?? '').split('\n').slice(0, 40).join('\n')
  const showFlow = step.inputs.length > 0 && step.outputs.length > 0
  const showWhy = step.status !== 'template' && step.why.trim().length > 0

  return <article
    id={stepAnchor(step.step_id)}
    className={`mo-mech-card mo-mech-phase-${step.phase}${step.status === 'unconfirmed' ? ' mo-mech-card--unconfirmed' : ''}${step.status === 'template' ? ' mo-mech-card--template' : ''}`}
    title={step.status === 'unconfirmed' ? UNCONFIRMED_HINT : undefined}
  >
    <header className="mo-mech-card-head">
      <h3><span className="mo-mech-card-order">{number ?? step.order}</span> {inlineCode(step.title)}</h3>
      <span className="mo-mech-status">{STATUS_MARK[step.status]} {STATUS_TEXT[step.status]}</span>
    </header>
    <p><strong className="mo-mech-label">做什么</strong>{inlineCode(step.what)}</p>
    {showFlow && <p><strong className="mo-mech-label">输入 → 输出</strong>{inlineCode(step.inputs.join('、'))} → {inlineCode(step.outputs.join('、'))}</p>}
    {showWhy && <p className="mo-mech-why"><strong className="mo-mech-label">为什么这样设计</strong>{inlineCode(step.why)}</p>}
    {step.params.filter(isMeaningfulParam).length > 0 && <p className="mo-mech-card-params">
      <strong className="mo-mech-label">相关参数</strong>{step.params.filter(isMeaningfulParam).map((name) => <button key={name} type="button" className="mo-mech-param-jump" onClick={() => document.getElementById(`mech-param-${name}`)?.scrollIntoView()}>{name}</button>)}
    </p>}
    {step.locations[0] && <p className="mo-mech-loc">
      <strong className="mo-mech-label">代码位置</strong><code>{locationLabel(step.locations[0])}</code>
      <button type="button" onClick={() => setOpen((value) => !value)}>{open ? '收起' : '展开'}</button>
    </p>}
    {open && <pre className="mo-mech-excerpt">{excerpt}</pre>}
    {taskId && reportVersion && section && evidenceId && <ReportEvidenceLink taskId={taskId} reportVersion={reportVersion} section={section} evidenceId={evidenceId} evidence={evidence} ordinal={1} text={evidence ? `[${evidence.reader_ref}]` : `[${evidenceId}]`} />}
    {paperLink && <p><button type="button" onClick={() => document.getElementById(paperLink.anchorId)?.scrollIntoView({ behavior: 'smooth' })}>论文依据：{paperLink.title} — {paperLink.quote}</button></p>}
    {step.note && <p className="mo-mech-note">{inlineCode(step.note)}</p>}
  </article>
}
