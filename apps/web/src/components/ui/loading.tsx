import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

const UNIT = [
  [0, -0.58],
  [0.5516, -0.1792],
  [0.3409, 0.4692],
  [-0.3409, 0.4692],
  [-0.5516, -0.1792],
] as const

/**
 * Brand loader (AUDIT §4.2-1): the MO O-graph mark (same geometry as MoMark) coming alive while MO thinks.
 * A short cobalt arc orbits the ring, the five nodes light up in turn and the hub breathes — slow, calm cycles.
 * `done` stops every animation (the mark settles to the solid logo). ≤ 24px uses the heavier favicon weights.
 * Used wherever MO is generating: chat thinking/streaming, guided grading/planning, Studio generating.
 */
export function BrandLoader({ size = 48, done = false, className, label = '正在加载' }: { size?: number; done?: boolean; className?: string; label?: string }) {
  const small = size <= 24
  const r = small ? 19.5 : 20.5
  const w = small ? { ring: 3.2, edge: 2.4, node: 3.3, hub: 3.9 } : { ring: 2.8, edge: 1.6, node: 2.6, hub: 3 }
  const pts = UNIT.map(([x, y]) => [+(24 + x * r).toFixed(2), +(24 + y * r).toFixed(2)] as const)
  return (
    <svg
      viewBox="0 0 48 48"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      role="img"
      aria-label={label}
      className={cn('ui-loader', small && 'is-small', done && 'is-done', className)}
    >
      <circle className="ld-track" cx="24" cy="24" r={r} strokeWidth={w.ring} />
      <circle className="ld-orbit" cx="24" cy="24" r={r} strokeWidth={w.ring} strokeLinecap="round" pathLength="100" />
      <path className="ld-edges" d={pts.map(([x, y]) => `M24 24L${x} ${y}`).join('') + (small ? '' : `M${pts.map(([x, y]) => `${x} ${y}`).join('L')}Z`)} strokeWidth={w.edge} strokeLinejoin="round" />
      <g fill="currentColor" stroke="none">
        {pts.map(([x, y]) => <circle key={`${x}-${y}`} className="ld-node" cx={x} cy={y} r={w.node} />)}
        <circle className="ld-hub" cx="24" cy="24" r={w.hub} />
      </g>
    </svg>
  )
}

/** Phase text (AUDIT §4.2-3): each change slides up 4px and cross-fades; the active phase can shimmer. */
export function PhaseText({ text, shimmer = true, className, leading }: { text: string; shimmer?: boolean; className?: string; leading?: ReactNode }) {
  return (
    <span className={cn('ui-phase', className)} role="status" aria-live="polite">
      {leading}
      <span key={text} className={cn('ui-phase-text', shimmer && 'ui-shimmer-text')}>{text}</span>
    </span>
  )
}


export type SkeletonShape = 'answer' | 'lesson' | 'row' | 'rows' | 'doc'

/** Content-shaped skeleton (AUDIT §4.2-2): lead line + points (+ code block), or an output row. */
export function Skeleton({ shape = 'answer', className }: { shape?: SkeletonShape; className?: string }) {
  if (shape === 'row') {
    return (
      <div className={cn('ui-skel ui-skel-row', className)} aria-hidden="true">
        <i className="is-icon" />
        <span><i style={{ width: '62%' }} /><i style={{ width: '38%', height: 10 }} /></span>
      </div>
    )
  }
  if (shape === 'rows') {
    return (
      <div className={cn('ui-skel', className)} aria-hidden="true">
        {[0, 1, 2].map((key) => (
          <div key={key} className="ui-skel ui-skel-row"><i className="is-icon" /><span><i style={{ width: `${70 - key * 10}%` }} /><i style={{ width: '40%', height: 10 }} /></span></div>
        ))}
      </div>
    )
  }
  return (
    <div className={cn('ui-skel', className)} aria-hidden="true">
      <i className="is-lead" />
      <i className="is-point" style={{ width: '88%' }} />
      <i className="is-point" style={{ width: '76%' }} />
      <i className="is-point" style={{ width: shape === 'doc' ? '92%' : '60%' }} />
      {shape === 'lesson' ? <i className="is-code" /> : null}
      {shape === 'doc' ? <><i style={{ width: '70%', marginTop: 8 }} /><i style={{ width: '84%' }} /><i style={{ width: '52%' }} /></> : null}
    </div>
  )
}

/** Page-level wait: brand loader appears only after 600ms so fast loads never flash it. */
export function LoaderBlock({ phase, className, delayed = true }: { phase?: string; className?: string; delayed?: boolean }) {
  return (
    <div className={cn('ui-loader-block', delayed && 'is-delayed', className)} role="status" aria-label={phase ?? '正在加载'}>
      <BrandLoader size={56} label={phase ?? '正在加载'} />
      {phase ? <PhaseText text={phase} /> : null}
    </div>
  )
}
