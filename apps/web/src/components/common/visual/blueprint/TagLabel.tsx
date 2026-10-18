interface TagLabelProps {
  x: number
  y: number
  text: string
  /** 'outline'：蓝色描边小标签；'solid'：黑底白字 */
  variant?: 'outline' | 'solid'
}

/** A1 / A2 / Z AXIS 这类小标签（SVG，等宽 12px）。 */
export function TagLabel({ x, y, text, variant = 'outline' }: TagLabelProps) {
  const w = text.length * 7.4 + 10
  const solid = variant === 'solid'
  return (
    <g data-testid="tag-label" transform={`translate(${x} ${y})`}>
      <rect width={w} height={18} fill={solid ? '#0f1722' : '#ffffff'} stroke={solid ? 'none' : '#2F4FD0'} strokeWidth={1} />
      <text x={5} y={13} fontSize={12} fontFamily="var(--mo-font-mono)" fill={solid ? '#ffffff' : '#2F4FD0'}>
        {text}
      </text>
    </g>
  )
}
