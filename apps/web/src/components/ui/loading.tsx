import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

const OUTER = [
  [24, 12.11],
  [35.31, 20.33],
  [30.99, 33.62],
  [17.01, 33.62],
  [12.69, 20.33],
] as const

/**
 * Brand loader (AUDIT §4.2-1): the O-graph mark with a rotating dashed ring, flowing spokes and nodes that
 * light up in turn. `done` stops every animation (the mark settles) — callers fade it out when content lands.
 * Page/notebook-level waits only; never inside buttons.
 */
export function BrandLoader({ size = 48, done = false, className, label = '正在加载' }: { size?: number; done?: boolean; className?: string; label?: string }) {
  return (
    <svg
      viewBox="0 0 48 48"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      role="img"
      aria-label={label}
      className={cn('ui-loader', done && 'is-done', className)}
    >
      <circle className="ld-ring" cx="24" cy="24" r="20.5" strokeWidth="2.8" />
      <path className="ld-edges" d={OUTER.map(([x, y]) => `M24 24L${x} ${y}`).join('')} strokeWidth="1.4" opacity=".6" />
      <path d={`M${OUTER.map(([x, y]) => `${x} ${y}`).join('L')}Z`} strokeWidth="1.4" strokeLinejoin="round" opacity=".35" />
      <g fill="currentColor" stroke="none">
        {OUTER.map(([x, y]) => <circle key={x} className="ld-node" cx={x} cy={y} r="2.6" />)}
        <circle cx="24" cy="24" r="3" />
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
