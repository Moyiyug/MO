import { useState } from 'react'

import type { MechanismExplainer, MechanismFigure as MechanismFigureModel, MechanismPhase, ReportSnapshot } from '@/types'

import { MechanismFigure } from './MechanismFigure'
import { PHASE_LABEL, figureFor, pathFor, phasesOf } from './mechanismModel'

export function MechanismChapter({ mechanism, figures }: {
  mechanism?: MechanismExplainer | null
  figures?: MechanismFigureModel[]
}) {
  const repos = mechanism?.repos ?? []
  const phases = mechanism ? phasesOf(mechanism) : []
  const [picked, setPicked] = useState<MechanismPhase | null>(phases[0] ?? null)
  const [selectedStepId, setSelectedStepId] = useState<string | null>(null)
  if (repos.length === 0) return null
  const phase = picked && phases.includes(picked) ? picked : phases[0] ?? null
  const figure = phase ? figureFor({ mechanism_figures: figures } as ReportSnapshot, phase) : undefined

  return <section id="report-section-mechanism" className={`mo-report-article-section mo-mech${phase ? ` mo-mech-phase-${phase}` : ''}`}>
    <p className="mo-report-chapter-number">专题</p>
    <h2>它内部怎么运作</h2>
    <p className="mo-mech-sub">由程序沿代码追踪核心路径，每一步都标出代码位置。</p>
    <ul className="mo-mech-legend">
      <li>已确认 ●</li>
      <li>未确认 ◌（虚线）</li>
      <li>仅定位 ○（灰）</li>
    </ul>
    {phases.length > 0 && <div role="tablist" aria-label="机制阶段">
      {phases.map((item) => <button key={item} type="button" role="tab" aria-selected={item === phase} className={item === phase ? `mo-mech-phase-${item}` : undefined} onClick={() => { setPicked(item); setSelectedStepId(null) }}>{PHASE_LABEL[item]}</button>)}
    </div>}
    {figure
      ? <>
        <MechanismFigure figure={figure} selectedStepId={selectedStepId} onSelect={setSelectedStepId} />
        <div id={`mech-detail-${figure.layout.figure_id}`} />
      </>
      : <p className="mo-mech-missing">此版本报告没有流程图</p>}
    <div className="mo-mech-columns" data-cols={repos.length}>
      {repos.map((repo) => {
        const path = phase ? pathFor(repo, phase) : undefined
        return <div key={repo.source_uri}>
          <h3>{repo.repo_name}</h3>
          <span className="mo-mech-badge">{repo.binding_kind}</span>
          {repo.one_line && <p>{repo.one_line}</p>}
          {path && <p className="mo-mech-path">{path.title}</p>}
        </div>
      })}
    </div>
  </section>
}
