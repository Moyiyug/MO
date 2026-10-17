import type { CanonicalReportSectionKey, MechanismExplainer, MechanismPhase, MechanismStep, PaperScoutResult, ReportEvidenceIndexItem, RepoMechanism } from '@/types'

import { paperLinkFor } from '../papers/paperLabels'
import { pathFor } from './mechanismModel'
import { StepCard } from './StepCard'
import { inlineCode } from './inlineCode'

const PLACEHOLDER = '该仓库在这一步没有对应的实现，或没有追踪到'

export function AlignedSteps({ m, phase, rowNumberOf, papers, evidenceById, taskId, reportVersion, section }: {
  m: MechanismExplainer
  phase: MechanismPhase
  /** Figure row number for a step; falls back to the aligned row position. */
  rowNumberOf?: (stepId: string) => number | undefined
  papers?: PaperScoutResult | null
  evidenceById?: Map<string, ReportEvidenceIndexItem>
  taskId?: string
  reportVersion?: number
  section?: CanonicalReportSectionKey
}) {
  const linkFor = (repo: RepoMechanism | undefined, stepId: string) => (repo ? paperLinkFor(papers, repo.source_uri, stepId) : undefined)
  const alignment = m.alignments.find((item) => item.phase === phase)
  if (m.repos.length >= 2 && alignment) {
    return <div className="mo-mech-aligned">
      {alignment.note && <p className="mo-mech-align-note">{inlineCode(alignment.note)}</p>}
      {alignment.step_pairs.map((pair, index) => <div key={index} className="mo-mech-align" data-cols="2">
        {([pair[0], pair[1]] as const).map((stepId, side) => {
          const step = stepOf(m.repos[side], stepId)
          if (!step) return <div key={`gap-${index}-${side}`} className="mo-mech-placeholder">{PLACEHOLDER}</div>
          return <div key={step.step_id}>
            <span className="mo-mech-repo-tag">{m.repos[side]?.repo_name}</span>
            <StepCard step={step} number={rowNumberOf?.(step.step_id) ?? index + 1} paperLink={linkFor(m.repos[side], step.step_id)} evidenceById={evidenceById} taskId={taskId} reportVersion={reportVersion} section={section} />
          </div>
        })}
      </div>)}
    </div>
  }

  const repo = m.repos[0]
  const steps = repo ? pathFor(repo, phase)?.steps ?? [] : []
  return <div className="mo-mech-align" data-cols="1">
    {steps.map((step, index) => <div key={step.step_id}>
      <span className="mo-mech-repo-tag">{repo?.repo_name}</span>
      <StepCard step={step} number={rowNumberOf?.(step.step_id) ?? index + 1} paperLink={linkFor(repo, step.step_id)} evidenceById={evidenceById} taskId={taskId} reportVersion={reportVersion} section={section} />
    </div>)}
  </div>
}

function stepOf(repo: RepoMechanism | undefined, stepId: string | null): MechanismStep | undefined {
  if (!repo || !stepId) return undefined
  for (const path of repo.paths) {
    const found = path.steps.find((step) => step.step_id === stepId)
    if (found) return found
  }
  return undefined
}
