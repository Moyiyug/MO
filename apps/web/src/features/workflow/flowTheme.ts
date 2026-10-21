import type { NodeStatus } from '@/types/enums'

import type { HexTone } from '@/components/common/visual/blueprint/HexIcon'

/** 节点顶部黑色标签上的中文状态文案（固定宽度短词，不用 uiCopy 的长句）。 */
export const NODE_TAB_LABEL: Record<NodeStatus, string> = {
  pending: '待开始',
  running: '运行中',
  waiting_user: '待审批',
  completed: '已完成',
  failed: '失败',
  skipped: '已跳过',
}

export const NODE_HEX_TONE: Record<NodeStatus, HexTone> = {
  pending: 'blue-outline',
  running: 'blue',
  waiting_user: 'amber',
  completed: 'blue',
  failed: 'red',
  skipped: 'grey',
}

// Edge strokes mirror the M3 tokens in styles/m3.css (SVG strokes need literal colors).
const COBALT = '#2F4FD0' // --m3-primary
const WARN = '#B56A00' // --m3-warn
const ERROR = '#BA1A1A' // --m3-error
const OUTLINE = '#767680' // --m3-outline
const OUTLINE_VARIANT = '#A9ABB6' // between --m3-outline and --m3-outline-variant

export interface FlowEdgeTheme {
  stroke: string
  strokeWidth: number
  strokeDasharray?: string
  animated: boolean
}

/** 连线风格由目标节点状态决定：细线；运行中加粗并流动；未开始为虚线。 */
export function edgeThemeFor(targetStatus: NodeStatus | undefined): FlowEdgeTheme {
  switch (targetStatus) {
    case 'running':
      return { stroke: COBALT, strokeWidth: 1.8, animated: true }
    case 'completed':
      return { stroke: COBALT, strokeWidth: 1.2, animated: false }
    case 'waiting_user':
      return { stroke: WARN, strokeWidth: 1.4, strokeDasharray: '6 3', animated: false }
    case 'failed':
      return { stroke: ERROR, strokeWidth: 1.4, animated: false }
    case 'skipped':
      return { stroke: OUTLINE_VARIANT, strokeWidth: 1, strokeDasharray: '2 4', animated: false }
    default:
      return { stroke: OUTLINE, strokeWidth: 1, strokeDasharray: '4 4', animated: false }
  }
}
