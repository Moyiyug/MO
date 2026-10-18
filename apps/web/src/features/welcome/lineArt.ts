import { seededRandom } from '@/components/common/visual/blueprint/blueprintGeometry'

export interface LineSegment {
  x1: number
  y1: number
  x2: number
  y2: number
  /** 粗细层级：0 = 主干，越大越细 */
  depth: number
}

export interface BranchOptions {
  seed: number
  x: number
  y: number
  /** 起始角度（度，0 = 向右，90 = 向下） */
  angle: number
  length: number
  maxDepth?: number
}

/** 确定性的枝杈线稿（原创生成，非临摹）。 */
export function buildBranches({ seed, x, y, angle, length, maxDepth = 4 }: BranchOptions): LineSegment[] {
  const rand = seededRandom(seed)
  const segments: LineSegment[] = []
  const grow = (px: number, py: number, deg: number, len: number, depth: number) => {
    if (depth > maxDepth || len < 14) return
    const rad = (deg * Math.PI) / 180
    const nx = px + Math.cos(rad) * len
    const ny = py + Math.sin(rad) * len
    segments.push({ x1: px, y1: py, x2: nx, y2: ny, depth })
    const kids = depth === 0 ? 2 : rand() > 0.35 ? 2 : 1
    for (let i = 0; i < kids; i += 1) {
      const turn = (i === 0 ? -1 : 1) * (14 + rand() * 26)
      grow(nx, ny, deg + turn, len * (0.62 + rand() * 0.16), depth + 1)
    }
  }
  grow(x, y, angle, length, 0)
  return segments
}

export interface Feather {
  /** SVG polygon points */
  points: string
}

/**
 * 几何羽翼：从原点向一侧扇形展开的细长菱形羽片。
 * side = -1 向左，1 向右；越靠外的羽片越长、越向上。
 */
export function buildWing(ox: number, oy: number, side: -1 | 1, count: number, length: number): Feather[] {
  return Array.from({ length: Math.max(0, count) }, (_, i) => {
    const t = count > 1 ? i / (count - 1) : 0
    const deg = -8 - t * 62 // 向上展开 8°–70°
    const len = length * (0.55 + 0.45 * Math.sin(Math.PI * (0.25 + 0.75 * (1 - t))))
    const rad = (deg * Math.PI) / 180
    const tipX = ox + side * Math.cos(rad) * len
    const tipY = oy + Math.sin(rad) * len
    const width = 7 + (1 - t) * 8
    const dx = (tipX - ox) / len
    const dy = (tipY - oy) / len
    const mx = ox + (tipX - ox) * 0.4
    const my = oy + (tipY - oy) * 0.4
    const r = (n: number) => Math.round(n * 10) / 10
    return {
      points: [
        [ox, oy],
        [mx - dy * width, my + dx * width],
        [tipX, tipY],
        [mx + dy * width * 0.35, my - dx * width * 0.35],
      ]
        .map(([x, y]) => `${r(x)},${r(y)}`)
        .join(' '),
    }
  })
}

export interface LayeredFeather {
  /** 叶形路径（局部坐标，朝右，原点 = 羽根） */
  d: string
  /** 羽根位置：沿翼骨（肩 → 腕）分布 */
  x: number
  y: number
  /** 旋转角（度，SVG 方向：负 = 向上） */
  rotate: number
  /** 羽片长度（用于羽轴线） */
  len: number
}

export interface WingRow {
  row: 'primary' | 'secondary' | 'covert'
  feathers: LayeredFeather[]
}

const round1 = (n: number) => Math.round(n * 10) / 10

function leaf(len: number, width: number): string {
  const w = round1(width)
  return `M0,0 C${round1(len * 0.3)},${-w} ${round1(len * 0.8)},${round1(-w * 0.8)} ${round1(len)},0 C${round1(len * 0.8)},${round1(w * 0.8)} ${round1(len * 0.3)},${w} 0,0 Z`
}

/**
 * 分层羽翼（原创程序化）：羽根沿一条上拱的翼骨排布，
 * 初级飞羽 / 次级飞羽 / 覆羽三排，内侧向下垂、外侧向上扬。
 * 左翼由调用方用 scale(-1,1) 镜像。
 */
export function buildLayeredWing(length: number): WingRow[] {
  const rows: Array<{ row: WingRow['row']; count: number; scale: number; wf: number }> = [
    { row: 'primary', count: 9, scale: 0.92, wf: 0.13 },
    { row: 'secondary', count: 8, scale: 0.6, wf: 0.12 },
    { row: 'covert', count: 8, scale: 0.32, wf: 0.1 },
  ]
  return rows.map(({ row, count, scale, wf }) => ({
    row,
    feathers: Array.from({ length: count }, (_, i) => {
      const t = count > 1 ? i / (count - 1) : 0
      const len = length * scale * (0.72 + 0.28 * Math.sin(Math.PI * (0.15 + 0.85 * t)))
      return {
        d: leaf(len, len * wf),
        x: round1(36 + length * 0.6 * t),
        y: round1(-length * 0.34 * Math.sin(Math.PI * 0.8 * t) - (row === 'covert' ? 4 : 0)),
        rotate: round1(-(-34 + 80 * t)),
        len: round1(len),
      }
    }),
  }))
}
