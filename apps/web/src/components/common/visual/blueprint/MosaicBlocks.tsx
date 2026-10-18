import { useMemo } from 'react'

import { MOSAIC_TONE_FILL, generateMosaic, type MosaicOptions } from './blueprintGeometry'

interface MosaicBlocksProps extends MosaicOptions {
  x?: number
  y?: number
  /** 故障感：整体再叠一层水平偏移的蓝色副本 */
  glitch?: boolean
}

export function MosaicBlocks({ x = 0, y = 0, glitch = false, ...options }: MosaicBlocksProps) {
  const { seed, cols, rows, cell, density, cobaltRatio, redChance } = options
  const blocks = useMemo(
    () => generateMosaic({ seed, cols, rows, cell, density, cobaltRatio, redChance }),
    [seed, cols, rows, cell, density, cobaltRatio, redChance],
  )
  return (
    <g data-testid="mosaic-blocks" transform={`translate(${x} ${y})`} shapeRendering="crispEdges">
      {glitch ? (
        <g transform={`translate(${cell * 0.75} ${-cell * 0.5})`} opacity={0.35}>
          {blocks.filter((b) => b.tone === 'ink').map((b, i) => (
            <rect key={i} x={b.x} y={b.y} width={b.w} height={b.h} fill={MOSAIC_TONE_FILL.cobalt} />
          ))}
        </g>
      ) : null}
      {blocks.map((b, i) => (
        <rect key={i} x={b.x} y={b.y} width={b.w} height={b.h} fill={MOSAIC_TONE_FILL[b.tone]} />
      ))}
    </g>
  )
}
