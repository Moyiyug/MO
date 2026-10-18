/** Shared hex-array and prism geometry so the figure and the alignment test cannot drift. */

export interface Point {
  x: number
  y: number
}

export interface Bounds {
  minX: number
  minY: number
  maxX: number
  maxY: number
  cx: number
  cy: number
}

export type HexKind = 'c' | 'k' | 'w'

export interface HexCell {
  x: number
  y: number
  k: HexKind
}

/** Where the single group rotation is taken around. `graphic` is local (0, 0). */
export type HexPivot = 'graphic' | 'corner' | 'fill-center'

export const HEX_RADIUS = 46

/** Prism faces in the center-art frame. shardLift is applied later, as a translate. */
export const PRISM_FACES: readonly (readonly (readonly [number, number])[])[] = [
  [
    [0, -46],
    [40, -23],
    [0, 0],
    [-40, -23],
  ],
  [
    [-40, -23],
    [0, 0],
    [0, 46],
    [-40, 23],
  ],
  [
    [40, -23],
    [0, 0],
    [0, 46],
    [40, 23],
  ],
]

export function pointsAttr(points: readonly (readonly [number, number])[]): string {
  return points.map(([x, y]) => `${x},${y}`).join(' ')
}

export function boundsOf(points: readonly Point[]): Bounds {
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const point of points) {
    minX = Math.min(minX, point.x)
    minY = Math.min(minY, point.y)
    maxX = Math.max(maxX, point.x)
    maxY = Math.max(maxY, point.y)
  }
  return {
    minX,
    minY,
    maxX,
    maxY,
    cx: (minX + maxX) / 2,
    cy: (minY + maxY) / 2,
  }
}

export function hexVertex(radius: number, index: number): Point {
  const angle = (Math.PI / 3) * index + Math.PI / 6
  return {
    x: Math.round(radius * Math.cos(angle) * 10) / 10,
    y: Math.round(radius * Math.sin(angle) * 10) / 10,
  }
}

export function hexPoints(radius: number): string {
  return Array.from({ length: 6 }, (_, index) => {
    const vertex = hexVertex(radius, index)
    return `${vertex.x},${vertex.y}`
  }).join(' ')
}

export function hexStep(radius = HEX_RADIUS): number {
  return Math.sqrt(3) * radius + 3
}

export function buildHexCells(step = hexStep()): HexCell[] {
  const cells: HexCell[] = [{ x: 0, y: 0, k: 'w' }]
  for (let index = 0; index < 6; index += 1) {
    const angle = (Math.PI / 3) * index
    cells.push({
      x: Math.cos(angle) * step,
      y: Math.sin(angle) * step,
      k: index % 2 ? 'c' : 'k',
    })
  }
  for (let index = 0; index < 6; index += 2) {
    const angle = (Math.PI / 3) * index + Math.PI / 6
    cells.push({
      x: Math.cos(angle) * step * 1.732,
      y: Math.sin(angle) * step * 1.732,
      k: index % 4 ? 'k' : 'c',
    })
  }
  return cells
}

export const HEX_CELLS = buildHexCells()

export function cellVertices(cell: HexCell, radius = HEX_RADIUS): Point[] {
  return Array.from({ length: 6 }, (_, index) => {
    const vertex = hexVertex(radius, index)
    return { x: cell.x + vertex.x, y: cell.y + vertex.y }
  })
}

export function hexArrayVertices(
  cells: readonly HexCell[] = HEX_CELLS,
  radius = HEX_RADIUS,
): Point[] {
  return cells.flatMap((cell) => cellVertices(cell, radius))
}

export const HEX_ARRAY_BOUNDS = boundsOf(hexArrayVertices())

/**
 * Fill-box percentages for local (0, 0). Keyword `center` is the box midpoint,
 * which the three outer hexes pull off the prism.
 */
export function graphicCenterOrigin(bounds: Bounds = HEX_ARRAY_BOUNDS): Point {
  const width = bounds.maxX - bounds.minX
  const height = bounds.maxY - bounds.minY
  return {
    x: ((0 - bounds.minX) / width) * 100,
    y: ((0 - bounds.minY) / height) * 100,
  }
}

export const HEX_ARRAY_ORIGIN = graphicCenterOrigin()

export function hexArrayScale(shardOpen: number): number {
  return 0.8 + 0.25 * shardOpen
}

export function hexArrayDegrees(nodeTurn: number): number {
  return nodeTurn * 0.5
}

export function pivotPoint(pivot: HexPivot, bounds: Bounds = HEX_ARRAY_BOUNDS): Point {
  if (pivot === 'graphic') return { x: 0, y: 0 }
  if (pivot === 'corner') return { x: bounds.minX, y: bounds.minY }
  return { x: bounds.cx, y: bounds.cy }
}

/** Same composition as CSS `transform: rotate() scale()`: scale, then clockwise rotation. */
export function rotateAround(point: Point, degrees: number, origin: Point): Point {
  const radians = (degrees * Math.PI) / 180
  const cos = Math.cos(radians)
  const sin = Math.sin(radians)
  const dx = point.x - origin.x
  const dy = point.y - origin.y
  return {
    x: origin.x + dx * cos - dy * sin,
    y: origin.y + dx * sin + dy * cos,
  }
}

export function transformPoint(
  point: Point,
  nodeTurn: number,
  scale: number,
  pivot: HexPivot,
): Point {
  const origin = pivotPoint(pivot)
  const scaled = {
    x: origin.x + (point.x - origin.x) * scale,
    y: origin.y + (point.y - origin.y) * scale,
  }
  return rotateAround(scaled, hexArrayDegrees(nodeTurn), origin)
}

export function centerCellCenter(nodeTurn: number, scale: number, pivot: HexPivot): Point {
  const box = boundsOf(
    cellVertices(HEX_CELLS[0]).map((point) => transformPoint(point, nodeTurn, scale, pivot)),
  )
  return { x: box.cx, y: box.cy }
}

export function arrayCentroid(nodeTurn: number, scale: number, pivot: HexPivot): Point {
  const moved = hexArrayVertices().map((point) => transformPoint(point, nodeTurn, scale, pivot))
  const sum = moved.reduce(
    (acc, point) => ({ x: acc.x + point.x, y: acc.y + point.y }),
    { x: 0, y: 0 },
  )
  return { x: sum.x / moved.length, y: sum.y / moved.length }
}

export function prismLocalCenter(): Point {
  const box = boundsOf(
    PRISM_FACES.flatMap((face) => face.map(([x, y]) => ({ x, y }))),
  )
  return { x: box.cx, y: box.cy }
}

export function prismCenter(shardLift: number): Point {
  const local = prismLocalCenter()
  return { x: local.x, y: local.y - shardLift }
}

export function distance(a: Point, b: Point): number {
  return Math.hypot(a.x - b.x, a.y - b.y)
}
