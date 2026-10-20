/**
 * MO brand marks, hand-authored line geometry (cobalt #2F4FD0 by default via currentColor):
 * a thin-line M and an O ring holding a small node graph — "seeing the structure of the code".
 * public/favicon.svg is the 16px-safe variant (no pentagon rim, heavier strokes).
 */
import { cn } from '@/lib/utils'

const OUTER = [
  [0, -0.58],
  [0.5516, -0.1792],
  [0.3409, 0.4692],
  [-0.3409, 0.4692],
  [-0.5516, -0.1792],
] as const

function OGraph({ cx, cy, r, ring, edge, node, hub, rim }: { cx: number; cy: number; r: number; ring: number; edge: number; node: number; hub: number; rim: boolean }) {
  const pts = OUTER.map(([x, y]) => [+(cx + x * r).toFixed(2), +(cy + y * r).toFixed(2)] as const)
  const spokes = pts.map(([x, y]) => `M${cx} ${cy}L${x} ${y}`).join('')
  const rimPath = rim ? `M${pts.map(([x, y]) => `${x} ${y}`).join('L')}Z` : ''
  return (
    <>
      <circle cx={cx} cy={cy} r={r} strokeWidth={ring} />
      <path d={spokes + rimPath} strokeWidth={edge} strokeLinejoin="round" />
      <g fill="currentColor" stroke="none">
        {pts.map(([x, y]) => <circle key={`${x}-${y}`} cx={x} cy={y} r={node} />)}
        <circle cx={cx} cy={cy} r={hub} />
      </g>
    </>
  )
}

export function MoLockup({ className, title = 'MO' }: { className?: string; title?: string }) {
  return (
    <svg viewBox="0 0 102 48" fill="none" stroke="currentColor" role="img" aria-label={title} className={cn('mo-logo', className)}>
      <path d="M4 44V4l21 26L46 4v40" strokeWidth={2.8} strokeLinejoin="miter" strokeMiterlimit={10} />
      <OGraph cx={78} cy={24} r={20} ring={2.8} edge={1.4} node={2.4} hub={2.8} rim />
    </svg>
  )
}

/** The O-graph alone. `small` (≤ 24px) drops the pentagon rim and thickens strokes; `bold` is the 28px header weight. */
export function MoMark({ className, small = false, title = 'MO', weight = 'regular' }: { className?: string; small?: boolean; title?: string; weight?: 'regular' | 'bold' }) {
  return (
    <svg viewBox="0 0 48 48" fill="none" stroke="currentColor" className={cn('mo-logo', className)} {...(title ? { role: 'img', 'aria-label': title } : { 'aria-hidden': true })}>
      {weight === 'bold' ? (
        <OGraph cx={24} cy={24} r={20.3} ring={3.4} edge={2} node={3} hub={3.4} rim />
      ) : small ? (
        <OGraph cx={24} cy={24} r={19.5} ring={3} edge={2.7} node={3.3} hub={3.9} rim={false} />
      ) : (
        <OGraph cx={24} cy={24} r={20.5} ring={2.8} edge={1.6} node={2.6} hub={3} rim />
      )}
    </svg>
  )
}
