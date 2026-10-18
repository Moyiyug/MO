import { buildAxisTicks } from './blueprintGeometry'

interface CoordinateAxesProps {
  /** 原点（SVG 坐标） */
  cx: number
  cy: number
  /** 横轴/纵轴单侧长度 */
  halfWidth: number
  halfHeight: number
  step?: number
  stroke?: string
  /** 是否显示刻度标签（Y2 / -Y3 …）；小尺寸下建议关闭 */
  labels?: boolean
}

/** 钴蓝细线坐标轴 + 刻度 + 少量标签。纯 SVG，无交互。 */
export function CoordinateAxes({
  cx,
  cy,
  halfWidth,
  halfHeight,
  step = 36,
  stroke = '#2F4FD0',
  labels = true,
}: CoordinateAxesProps) {
  const yTicks = buildAxisTicks({ halfLength: halfHeight, step, prefix: 'Y' })
  const xTicks = buildAxisTicks({ halfLength: halfWidth, step, prefix: 'X' })
  return (
    <g data-testid="coordinate-axes" stroke={stroke} strokeWidth={1} fill="none">
      <line x1={cx} y1={cy - halfHeight} x2={cx} y2={cy + halfHeight} />
      <line x1={cx - halfWidth} y1={cy} x2={cx + halfWidth} y2={cy} />
      {yTicks.map((t) => (
        <g key={`y${t.offset}`}>
          <line x1={cx - (t.major ? 7 : 4)} x2={cx + (t.major ? 7 : 4)} y1={cy + t.offset} y2={cy + t.offset} />
          {labels && t.label ? (
            <text x={cx + 11} y={cy + t.offset + 4} fill={stroke} stroke="none" fontSize={12} fontFamily="var(--mo-font-mono)">
              {t.label}
            </text>
          ) : null}
        </g>
      ))}
      {xTicks.map((t) => (
        <line key={`x${t.offset}`} y1={cy - (t.major ? 7 : 4)} y2={cy + (t.major ? 7 : 4)} x1={cx + t.offset} x2={cx + t.offset} />
      ))}
      <polygon points={`${cx - 4},${cy + halfHeight - 8} ${cx + 4},${cy + halfHeight - 8} ${cx},${cy + halfHeight}`} fill={stroke} stroke="none" />
    </g>
  )
}
