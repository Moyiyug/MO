import { useState } from 'react'

import type { CanonicalReportSectionKey, MechanismExplainer, MechanismFigure as MechanismFigureModel, MechanismPhase, PaperScoutResult, ReportEvidenceIndexItem, ReportSnapshot } from '@/types'

import { InsightCards } from './InsightCards'
import { MechanismFigure } from './MechanismFigure'
import { ParamCards } from './ParamCards'
import { StepDetailPanel } from './StepDetailPanel'
import { UncoveredList } from './UncoveredList'
import { PHASE_LABEL, figureFor, pathFor, phasesOf } from './mechanismModel'
import { inlineCode } from './inlineCode'
import { repoSkipText } from '@/lib/ingestFailure'

export function MechanismChapter({ mechanism, figures, papers, evidenceById, taskId, reportVersion, section = 'research_landscape' }: {
  mechanism?: MechanismExplainer | null
  figures?: MechanismFigureModel[]
  papers?: PaperScoutResult | null
  evidenceById?: Map<string, ReportEvidenceIndexItem>
  taskId?: string
  reportVersion?: number
  section?: CanonicalReportSectionKey
}) {
  const repos = mechanism?.repos ?? []
  const phases = mechanism ? phasesOf(mechanism) : []
  const [picked, setPicked] = useState<MechanismPhase | null>(phases[0] ?? null)
  const [selectedStepId, setSelectedStepId] = useState<string | null>(null)
  if (!mechanism || repos.length === 0) return null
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
    {phases.length > 0 && <div role="tablist" aria-label="机制阶段" className="mo-mech-tabs">
      {phases.map((item) => <button key={item} type="button" role="tab" aria-selected={item === phase} className={item === phase ? `mo-mech-phase-${item}` : undefined} onClick={() => { setPicked(item); setSelectedStepId(null) }}>{PHASE_LABEL[item]}</button>)}
    </div>}
    {figure
      ? <>
        <MechanismFigure figure={figure} selectedStepId={selectedStepId} onSelect={setSelectedStepId} />
        <div id={`mech-detail-${figure.layout.figure_id}`}>
          <StepDetailPanel m={mechanism} figure={figure} papers={papers} selectedStepId={selectedStepId} onClose={() => setSelectedStepId(null)} evidenceById={evidenceById} taskId={taskId} reportVersion={reportVersion} section={section} />
        </div>
      </>
      : <p className="mo-mech-missing">此版本报告没有流程图</p>}
    <h3 className="mo-mech-subhead">仓库概览</h3>
    <div className="mo-mech-columns" data-cols={repos.length}>
      {repos.map((repo) => {
        const path = phase ? pathFor(repo, phase) : undefined
        return <div key={repo.source_uri} className="mo-mech-repo">
          <div className="mo-mech-repo-head"><h3>{repo.repo_name}</h3>
          {bindingLabel(repo.binding_kind) && <span className="mo-mech-badge">{bindingLabel(repo.binding_kind)}</span>}</div>
          {repo.size_note && <p className="mo-mech-size-note" role="note">{repo.size_note}</p>}
          {(repo.status === 'skipped' || repo.status === 'failed') && <p className="mo-mech-size-note" role="note">{repoSkipText(repo.skip_reason)}</p>}
          {repo.one_line && <p>{inlineCode(repo.one_line)}</p>}
          {path && <p className="mo-mech-path">{inlineCode(path.title)}</p>}
        </div>
      })}
    </div>
    {repos.some((repo) => repo.params.length > 0) && <h3 className="mo-mech-subhead">关键参数</h3>}
    <ParamCards params={repos.flatMap((repo) => repo.params)} />
    {repos.map((repo) => <InsightCards key={repo.source_uri} repo={repo} />)}
    <UncoveredList items={repos.flatMap((repo) => (phase ? pathFor(repo, phase)?.uncovered ?? [] : []))} />
    <p className="mo-mech-coverage">本章读取 {repos.reduce((sum, repo) => sum + repo.coverage.files_read, 0)} 个文件、追踪 {repos.reduce((sum, repo) => sum + repo.coverage.functions_traced, 0)} 个函数、调用模型 {repos.reduce((sum, repo) => sum + repo.coverage.llm_calls, 0)} 次</p>
  </section>
}

const BINDING_LABEL: Record<string, string> = {
  pure_python: '纯 Python',
  cpython: 'C 扩展',
  ctypes: 'ctypes 调用',
  cython: 'Cython',
  swig: 'SWIG',
}

/** Raw binding kinds are internal; hide the ones we could not determine. */
export function bindingLabel(kind: string | null | undefined): string | null {
  if (!kind || kind === 'unknown') return null
  return BINDING_LABEL[kind] ?? kind
}
