import type {
  CodeLocation,
  MechanismExplainer,
  MechanismFigure,
  MechanismPath,
  MechanismPhase,
  RepoMechanism,
  ReportSnapshot,
} from '@/types'

export const PHASE_LABEL: Record<MechanismPhase, string> = {
  build: '建索引',
  query: '查询',
  train: '训练',
  predict: '预测',
  forward: '前向计算',
  load: '加载模型',
  generate: '生成推理',
  persist: '持久化',
  other: '其他',
}

export const STATUS_LABEL = {
  confirmed: '已确认',
  unconfirmed: '未确认',
  template: '仅定位',
} as const

/** 按各仓库 paths 的出现顺序去重。 */
export function phasesOf(mechanism: MechanismExplainer): MechanismPhase[] {
  const seen = new Set<MechanismPhase>()
  const phases: MechanismPhase[] = []
  for (const repo of mechanism.repos) {
    for (const path of repo.paths) {
      if (seen.has(path.phase)) continue
      seen.add(path.phase)
      phases.push(path.phase)
    }
  }
  return phases
}

export function pathFor(repo: RepoMechanism, phase: MechanismPhase): MechanismPath | undefined {
  return repo.paths.find((path) => path.phase === phase)
}

export function locationLabel(location: CodeLocation): string {
  if (location.end_line <= location.start_line) return `${location.path}:L${location.start_line}`
  return `${location.path}:L${location.start_line}-L${location.end_line}`
}

/** HTML id：只保留字母、数字、下划线和连字符。 */
export function stepAnchor(stepId: string): string {
  return `mech-step-${stepId.replace(/[^A-Za-z0-9_-]+/g, '-')}`
}

export function figureFor(snapshot: ReportSnapshot, phase: MechanismPhase): MechanismFigure | undefined {
  return snapshot.mechanism_figures?.find((figure) => figure.phase === phase)
}
