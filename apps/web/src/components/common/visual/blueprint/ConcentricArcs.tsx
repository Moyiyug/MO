import { concentricRadii } from './blueprintGeometry'

interface ConcentricArcsProps {
  cx: number
  cy: number
  count?: number
  innerRadius?: number
  gap?: number
  stroke?: string
  /** 圆周裁切：true 时每圈只画一段弧，更像仪表 */
  partial?: boolean
}

export function ConcentricArcs({
  cx,
  cy,
  count = 4,
  innerRadius = 48,
  gap = 44,
  stroke = '#2F4FD0',
  partial = false,
}: ConcentricArcsProps) {
  return (
    <g data-testid="concentric-arcs" fill="none" stroke={stroke} strokeWidth={1}>
      {concentricRadii(count, innerRadius, gap).map((r, i) =>
        partial ? (
          <path
            key={r}
            d={`M ${cx + r} ${cy} A ${r} ${r} 0 ${i % 2 ? 1 : 0} 0 ${cx} ${cy - r}`}
            strokeDasharray={i % 2 ? '2 5' : undefined}
          />
        ) : (
          <circle key={r} cx={cx} cy={cy} r={r} strokeDasharray={i % 2 ? '2 5' : undefined} />
        ),
      )}
    </g>
  )
}
