import type { WorkspacePanel } from '@/components/common/ResponsiveWorkspace'

type SidePanel = Exclude<WorkspacePanel, 'main'>

export interface WorkspaceSelection {
  active: WorkspacePanel
  preferred: SidePanel
  left: boolean
  right: boolean
}

export const initialWorkspaceSelection: WorkspaceSelection = {
  active: 'main', preferred: 'left', left: true, right: true,
}

export const WORKSPACE_GAP = 16
export const WORKSPACE_RAIL_WIDTH = 52

export function activateWorkspacePanel(selection: WorkspaceSelection, panel: WorkspacePanel): WorkspaceSelection {
  return panel === 'main'
    ? { ...selection, active: panel }
    : { ...selection, active: panel, preferred: panel, [panel]: true }
}

export function closeWorkspacePanel(selection: WorkspaceSelection, panel: SidePanel): WorkspaceSelection {
  return { ...selection, active: 'main', [panel]: false }
}

export function resolveWorkspaceLayout(
  viewport: number,
  available: number,
  selection: WorkspaceSelection,
  reader: boolean,
  note: boolean,
  research = false,
) {
  const wide = viewport >= 1440
  const mainMinimum = wide ? 560 : 520
  const leftWidth = wide ? (reader ? 400 : 280) : (reader ? 360 : 320)
  const rightWidth = research && wide ? 352 : wide ? (note ? 440 : 300) : (note ? 360 : 320)
  const widths = { left: leftWidth, right: rightWidth }
  const selectedWidths = ([ 'left', 'right' ] as const).filter((side) => selection[side]).map((side) => widths[side])
  const minimumSide = selection.active === 'main'
    ? Math.min(...(selectedWidths.length ? selectedWidths : [wide ? 280 : 320]))
    : widths[selection.active]
  if (viewport < 1024 || available < mainMinimum + WORKSPACE_GAP + minimumSide) {
    return { compact: true, panels: [selection.active], leftWidth, rightWidth, leftRail: false, rightRail: false }
  }

  const other = selection.preferred === 'left' ? 'right' : 'left'
  let remaining = available - mainMinimum
  const visible = new Set<WorkspacePanel>(['main'])
  for (const side of [selection.preferred, other] as const) {
    const cost = widths[side] + WORKSPACE_GAP
    if (!selection[side] || remaining < cost || (!wide && visible.size > 1)) continue
    visible.add(side)
    remaining -= cost
  }
  const leftRail = wide && !selection.left && remaining >= WORKSPACE_RAIL_WIDTH + WORKSPACE_GAP
  if (leftRail) remaining -= WORKSPACE_RAIL_WIDTH + WORKSPACE_GAP
  const rightRail = wide && !selection.right && remaining >= WORKSPACE_RAIL_WIDTH + WORKSPACE_GAP
  const order: WorkspacePanel[] = ['left', 'main', 'right']

  return { compact: false, panels: order.filter((panel) => visible.has(panel)), leftWidth, rightWidth, leftRail, rightRail }
}
