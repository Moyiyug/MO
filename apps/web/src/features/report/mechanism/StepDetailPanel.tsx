import { useEffect, useRef, useState, type RefObject } from 'react'

import type { CanonicalReportSectionKey, FigureRow, MechanismExplainer, MechanismFigure, MechanismStep, PaperScoutResult, ReportEvidenceIndexItem } from '@/types'

import { paperLinkFor } from '../papers/paperLabels'
import { AlignedSteps } from './AlignedSteps'
import { StepCard } from './StepCard'
import { stepNumbers } from './mechanismModel'

const PLACEHOLDER = '该仓库在这一步没有对应的实现，或没有追踪到'

export function StepDetailPanel({ m, figure, papers, selectedStepId, onClose, evidenceById, taskId, reportVersion, section }: {
  m: MechanismExplainer
  figure: MechanismFigure
  papers?: PaperScoutResult | null
  selectedStepId: string | null
  onClose: () => void
  evidenceById?: Map<string, ReportEvidenceIndexItem>
  taskId?: string
  reportVersion?: number
  section?: CanonicalReportSectionKey
}) {
  const [showAll, setShowAll] = useState(false)
  const titleRef = useRef<HTMLHeadingElement>(null)
  const row = selectedStepId ? rowFor(figure, selectedStepId) : undefined

  useEffect(() => {
    if (selectedStepId) titleRef.current?.focus({ preventScroll: true })
  }, [selectedStepId])

  const close = () => {
    const current = selectedStepId
    setShowAll(false)
    onClose()
    if (!current) return
    const node = document.querySelector(`[data-step-id="${current.replace(/"/g, '')}"]`)
    if (node instanceof HTMLElement || node instanceof SVGElement) node.focus({ preventScroll: true })
  }

  return <div key={selectedStepId ?? (showAll ? 'all' : 'hint')} className="mo-mech-detail-shell">
    <div>
      {!selectedStepId && <>
        <div className="mo-mech-detail-bar">
          <p className="mo-mech-missing">点击图中任一步，查看讲解和代码位置</p>
          <button type="button" className="mo-mech-btn" aria-expanded={showAll} onClick={() => setShowAll((value) => !value)}>{showAll ? '收起全部步骤' : '展开全部步骤'}</button>
        </div>
        {showAll && <AlignedSteps m={m} phase={figure.phase} papers={papers} rowNumberOf={(stepId) => stepNumbers(figure.layout).get(stepId)} evidenceById={evidenceById} taskId={taskId} reportVersion={reportVersion} section={section} />}
      </>}
      {selectedStepId && row && <SelectedRow
        m={m}
        figure={figure}
        papers={papers}
        row={row}
        titleRef={titleRef}
        onClose={close}
        evidenceById={evidenceById}
        taskId={taskId}
        reportVersion={reportVersion}
        section={section}
      />}
    </div>
  </div>
}

function SelectedRow({ m, figure, papers, row, titleRef, onClose, evidenceById, taskId, reportVersion, section }: {
  m: MechanismExplainer
  figure: MechanismFigure
  papers?: PaperScoutResult | null
  row: FigureRow
  titleRef: RefObject<HTMLHeadingElement | null>
  onClose: () => void
  evidenceById?: Map<string, ReportEvidenceIndexItem>
  taskId?: string
  reportVersion?: number
  section?: CanonicalReportSectionKey
}) {
  const steps = row.cells.map((cell) => cell ? findStep(m, cell.step_id) ?? null : null)
  const notes = row.diff ? diffNotes(steps[0] ?? null, steps[1] ?? null) : []
  return <>
    <header className="mo-mech-detail-head">
      <h3 tabIndex={-1} ref={titleRef}>第 {row.index + 1} 行 · {figure.layout.number}</h3>
      <button type="button" className="mo-mech-btn" onClick={onClose}>关闭</button>
    </header>
    {notes.length > 0 && <p className="mo-mech-align-note">{notes.join('，')}</p>}
    <div className="mo-mech-pair" data-cols={row.cells.length === 1 ? 1 : 2}>
      {row.cells.map((cell, index) => {
        const step = cell ? findStep(m, cell.step_id) : undefined
        if (!step) return <div key={`gap-${row.index}-${index}`} className="mo-mech-placeholder">{PLACEHOLDER}</div>
        return <div key={step.step_id}>
          <span className="mo-mech-repo-tag">{figure.layout.columns[index]}</span>
          <StepCard step={step} number={stepNumbers(figure.layout).get(step.step_id) ?? row.index + 1} paperLink={cell ? paperLinkFor(papers, m.repos[cell.repo_index]?.source_uri ?? '', step.step_id) : undefined} evidenceById={evidenceById} taskId={taskId} reportVersion={reportVersion} section={section} />
        </div>
      })}
    </div>
  </>
}

function rowFor(figure: MechanismFigure, stepId: string): FigureRow | undefined {
  return figure.layout.rows.find((row) => row.cells.some((cell) => cell?.step_id === stepId))
}

function findStep(m: MechanismExplainer, stepId: string): MechanismStep | undefined {
  for (const repo of m.repos) {
    for (const path of repo.paths) {
      const found = path.steps.find((step) => step.step_id === stepId)
      if (found) return found
    }
  }
  return undefined
}

function diffNotes(left: MechanismStep | null, right: MechanismStep | null): string[] {
  if (!left || !right) return ['只有一边有这一步']
  const notes: string[] = []
  if (left.status !== right.status) notes.push('确认程度不同')
  if (left.locations[0]?.language !== right.locations[0]?.language) notes.push('实现语言不同')
  return notes
}
