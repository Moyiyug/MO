import type { FigureCell, FigureLayout, FigureRow, MechanismFigure as MechanismFigureModel } from '@/types'

import { STATUS_LABEL, stepNumbers } from './mechanismModel'
import {
  ACCENT,
  BOX_PAD_X,
  BOX_PAD_Y,
  COL_GAP,
  COL_W,
  COL_W_SINGLE,
  DASH,
  DIFF_BAND,
  DIFF_MARK,
  DOT_R,
  EMPTY_LABEL,
  FONT,
  FONT_PX,
  GUTTER,
  HEADER_H,
  INK,
  LEGEND,
  LINE,
  LINE_H,
  LOOP_LANE,
  MUTED,
  PAD,
  PAPER,
  STROKE,
} from './figureTokens'

const FIG_SCALE = 1.4

export function MechanismFigure({ figure, selectedStepId, onSelect }: {
  figure: MechanismFigureModel
  selectedStepId: string | null
  onSelect: (stepId: string | null) => void
}) {
  const layout = figure.layout
  const titleId = `${layout.figure_id}-title`
  const descId = `${layout.figure_id}-desc`
  const choose = (stepId: string) => onSelect(selectedStepId === stepId ? null : stepId)
  const numbers = stepNumbers(layout)

  return <figure className="mo-fig" data-cols={layout.columns.length}>
    <svg viewBox={`0 0 ${layout.width} ${layout.height}`} width="100%" style={{ maxWidth: Math.round(layout.width * FIG_SCALE) }} role="group" aria-labelledby={`${titleId} ${descId}`} fontFamily={FONT} fontSize={FONT_PX}>
      <title id={titleId}>{layout.number} {layout.caption}</title>
      <desc id={descId}>{layout.desc}</desc>
      <defs>
        <marker id={`${layout.figure_id}-arrow`} markerHeight="6" markerWidth="6" orient="auto" refX="6" refY="3" viewBox="0 0 6 6">
          <path d="M0,0 L6,3 L0,6 Z" fill={LINE} />
        </marker>
      </defs>
      <g className="mo-fig-header">
        {layout.columns.map((name, index) => {
          const box = columnBox(layout, index)
          return <text key={name} fill={INK} fontSize={FONT_PX} fontWeight="700" x={box.x + BOX_PAD_X} y={PAD + HEADER_H - 10}>{name}</text>
        })}
      </g>
      <g className="mo-fig-rows">
        {layout.rows.map((row) => <Row key={row.index} layout={layout} row={row} numbers={numbers} selectedStepId={selectedStepId} figureId={layout.figure_id} onChoose={choose} />)}
      </g>
      <g className="mo-fig-edges" pointerEvents="none">
        {layout.edges.map((edge) => {
          const label = edge.kind === 'loop' && edge.label ? loopLabelPoint(edge.d) : null
          return <g key={`${edge.kind}-${edge.source}-${edge.target}`}>
            <path d={edge.d} fill="none" markerEnd={`url(#${layout.figure_id}-arrow)`} stroke={LINE} strokeWidth={STROKE} strokeDasharray={edge.kind === 'loop' ? DASH : undefined} />
            {label && edge.label && <text className="mo-fig-looplabel" fill={MUTED} fontSize={11} textAnchor="middle" x={label.x} y={label.y} transform={label.vertical ? `rotate(-90 ${label.x} ${label.y})` : undefined} paintOrder="stroke" stroke={PAPER} strokeWidth={3}>{edge.label}</text>}
          </g>
        })}
      </g>
      <Legend layout={layout} />
    </svg>
    <figcaption style={{ textAlign: 'center', fontSize: 13, color: MUTED }}>
      <strong>{layout.number}</strong>
      {'\u3000'}
      {layout.caption}
    </figcaption>
  </figure>
}

function Row({ layout, row, numbers, selectedStepId, figureId, onChoose }: {
  layout: FigureLayout
  row: FigureRow
  numbers: Map<string, number>
  selectedStepId: string | null
  figureId: string
  onChoose: (stepId: string) => void
}) {
  const pairedId = pairStepId(row, selectedStepId)
  return <g className="mo-fig-row" data-diff={row.diff} data-row={row.index}>
    {row.diff && <>
      <rect className="mo-fig-diffband" fill={DIFF_BAND} height={row.h} width={layout.width} x={0} y={row.y} />
      <text className="mo-fig-diffmark" fill={DIFF_MARK} fontSize={FONT_PX} x={PAD + 16} y={textBaseline(row.y, row.h)}>≠</text>
    </>}
    <text className="mo-fig-rowno" fill={MUTED} fontSize={FONT_PX} x={PAD + 2} y={textBaseline(row.y, row.h)}>{row.index + 1}</text>
    {row.cells.map((cell, index) => cell
      ? <Step key={cell.step_id} cell={cell} number={numbers.get(cell.step_id) ?? row.index + 1} selected={cell.step_id === selectedStepId} paired={cell.step_id === pairedId} figureId={figureId} onChoose={onChoose} />
      : <EmptyCell key={`empty-${row.index}-${index}`} layout={layout} row={row} index={index} />)}
  </g>
}

function Step({ cell, number, selected, paired, figureId, onChoose }: {
  cell: FigureCell
  number: number
  selected: boolean
  paired: boolean
  figureId: string
  onChoose: (stepId: string) => void
}) {
  const template = cell.status === 'template'
  const stroke = template ? MUTED : INK
  const textFill = template ? MUTED : INK
  const lines = joinOrphanClose(cell.lines)
  const title = lines.join('').replace(/（(未确认|仅定位|已确认)）$/, '')
  const textX = cell.x + BOX_PAD_X + 24
  const textY = cell.y + BOX_PAD_Y + FONT_PX
  const showNumber = cell.step_id !== 'overflow'
  const cx = cell.x + BOX_PAD_X + DOT_R
  const cy = cell.y + Math.floor(cell.h / 2)
  return <g
    className="mo-fig-step"
    data-status={cell.status}
    data-step-id={cell.step_id}
    role="button"
    tabIndex={0}
    aria-expanded={selected}
    aria-controls={`mech-detail-${figureId}`}
    aria-label={`第 ${number} 步：${title}（${STATUS_LABEL[cell.status]}）`}
    style={{ cursor: 'pointer' }}
    onClick={() => onChoose(cell.step_id)}
    onKeyDown={(event) => {
      if (event.key !== 'Enter' && event.key !== ' ') return
      event.preventDefault()
      onChoose(cell.step_id)
    }}
  >
    <rect fill={PAPER} height={cell.h} rx={4} stroke={stroke} strokeWidth={STROKE} strokeDasharray={cell.status === 'unconfirmed' ? DASH : undefined} width={cell.w} x={cell.x} y={cell.y} />
    {selected && <rect fill="none" height={cell.h + 6} rx={6} stroke={ACCENT} strokeWidth={2} width={cell.w + 6} x={cell.x - 3} y={cell.y - 3} />}
    {paired && !selected && <rect fill="none" height={cell.h + 4} rx={5} stroke={ACCENT} strokeWidth={1} width={cell.w + 4} x={cell.x - 2} y={cell.y - 2} />}
    {showNumber && <>
      <circle cx={cx} cy={cy} fill={ACCENT} r={DOT_R} />
      <text fill={PAPER} fontSize={11} textAnchor="middle" x={cx} y={cy + 4}>{number}</text>
    </>}
    <text fill={textFill} fontSize={FONT_PX} x={textX} y={textY}>
      {lines.map((line, index) => <tspan key={`${index}-${line}`} dy={index === 0 ? 0 : LINE_H} x={textX}>{line}</tspan>)}
    </text>
  </g>
}

function EmptyCell({ layout, row, index }: { layout: FigureLayout; row: FigureRow; index: number }) {
  const box = columnBox(layout, index)
  return <g className="mo-fig-empty">
    <text fill={MUTED} fontSize={12} textAnchor="middle" x={box.x + Math.floor(box.w / 2)} y={row.y + Math.floor(row.h / 2) + 4}>{EMPTY_LABEL}</text>
  </g>
}

function Legend({ layout }: { layout: FigureLayout }) {
  const last = layout.rows[layout.rows.length - 1]
  const bottom = last ? last.y + last.h : PAD + HEADER_H
  return <g className="mo-fig-legend">
    <text fill={MUTED} fontSize={12} x={PAD} y={bottom + 20}>{LEGEND}</text>
  </g>
}

function columnBox(layout: FigureLayout, index: number): { x: number; w: number } {
  for (const row of layout.rows) {
    const cell = row.cells[index]
    if (cell) return { x: cell.x, w: cell.w }
  }
  const count = Math.max(layout.columns.length, 1)
  const colW = count === 1 ? COL_W_SINGLE : COL_W
  return { x: PAD + GUTTER + index * (colW + LOOP_LANE + COL_GAP), w: colW }
}

function textBaseline(y: number, height: number): number {
  return y + Math.floor(height / 2) + 4
}

function pairStepId(row: FigureRow, selectedStepId: string | null): string | null {
  if (!selectedStepId) return null
  const cells = row.cells.filter((cell): cell is FigureCell => cell !== null && cell.step_id !== 'overflow')
  const selected = cells.find((cell) => cell.step_id === selectedStepId)
  if (!selected) return null
  return cells.find((cell) => cell.repo_index !== selected.repo_index)?.step_id ?? null
}

/** Label sits just outside the vertical connector (never on it): rotated when the connector is tall, else beside it. */
function loopLabelPoint(path: string): { x: number; y: number; vertical: boolean } {
  const numbers = [...path.matchAll(/-?\d+/g)].map((match) => Number(match[0]))
  const laneX = numbers[2] ?? 0
  const span = Math.abs((numbers[3] ?? 0) - (numbers[1] ?? 0))
  const midY = Math.floor(((numbers[1] ?? 0) + (numbers[3] ?? 0)) / 2)
  return span >= 30 ? { x: laneX + 9, y: midY, vertical: true } : { x: laneX + 16, y: midY + 4, vertical: false }
}

/** Keep a closing bracket with the text before it, and drop a status suffix the title already carries. */
function joinOrphanClose(lines: string[]): string[] {
  const out = [...lines]
  while (out.length > 1 && /^[）)」』】]+$/.test(out[out.length - 1])) {
    const tail = out.pop() as string
    out[out.length - 1] += tail
  }
  return out
}
