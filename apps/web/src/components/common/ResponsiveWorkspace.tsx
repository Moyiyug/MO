import { Check } from 'lucide-react'
import { Fragment, type CSSProperties, type ReactNode, type Ref, type RefObject } from 'react'

export type WorkspacePanel = 'left' | 'main' | 'right'
type SidePanel = Exclude<WorkspacePanel, 'main'>

const positions: WorkspacePanel[] = ['left', 'main', 'right']

export function ResponsiveWorkspace({
  labels,
  panels,
  visiblePanels,
  rails,
  gridRef,
  gridStyle,
  panelButtons,
  onSelect,
}: {
  labels: Record<WorkspacePanel, string>
  panels: Record<WorkspacePanel, ReactNode>
  visiblePanels: readonly WorkspacePanel[]
  rails: Partial<Record<SidePanel, ReactNode>>
  gridRef: Ref<HTMLDivElement>
  gridStyle: CSSProperties
  panelButtons: RefObject<Partial<Record<WorkspacePanel, HTMLButtonElement | null>>>
  onSelect: (panel: WorkspacePanel) => void
}) {
  return (
    <>
      <div className="mo-nb-panel-switch" role="group" aria-label="工作区面板">
        {positions.map((panel) => {
          const visible = visiblePanels.includes(panel)
          return (
            <button
              key={panel}
              ref={(button) => { panelButtons.current[panel] = button }}
              type="button"
              aria-controls={`workspace-${panel}`}
              aria-pressed={visible}
              onClick={() => onSelect(panel)}
            >
              {visible ? <Check className="size-3.5 shrink-0" aria-hidden="true" /> : null}
              {labels[panel]}
            </button>
          )
        })}
      </div>
      <div className="mo-nb-grid" ref={gridRef} style={gridStyle}>
        {positions.map((panel) => (
          <Fragment key={panel}>
            <div
              id={`workspace-${panel}`}
              data-workspace-panel={panel}
              className="mo-nb-panel"
              hidden={!visiblePanels.includes(panel)}
            >
              {panels[panel]}
            </div>
            {panel !== 'main' ? rails[panel] : null}
          </Fragment>
        ))}
      </div>
    </>
  )
}
