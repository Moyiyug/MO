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

/** Receiver / plumbing names carry no tuning meaning for a reader. */
const MEANINGLESS_PARAMS = new Set(['self', 'cls', 'this', 'args', 'kwargs', '*args', '**kwargs'])

export function isMeaningfulParam(name: string): boolean {
  return !MEANINGLESS_PARAMS.has(name.trim().replace(/^`|`$/g, ''))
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

/** Badge number per step, counted per repo column (1, 2, 3 even where the other repo has extra rows). */
export function stepNumbers(layout: { rows: { cells: ({ step_id: string } | null)[] }[] }): Map<string, number> {
  const numbers = new Map<string, number>()
  const counts: number[] = []
  for (const row of layout.rows) {
    row.cells.forEach((cell, index) => {
      if (!cell || cell.step_id === 'overflow') return
      counts[index] = (counts[index] ?? 0) + 1
      numbers.set(cell.step_id, counts[index])
    })
  }
  return numbers
}

/** 调大/调小 only makes sense for numbers. Switches get 开启/关闭; text or object values get one neutral line. */
export function directionLabels(typical: string | null): [string, string] | null {
  const value = (typical ?? '').trim()
  if (!value || /\d/.test(value)) return ['↑ 调大', '↓ 调小']
  if (/^(true|false|on|off|是|否|开|关|开启|关闭)$/i.test(value)) return ['↑ 开启', '↓ 关闭']
  return null
}
