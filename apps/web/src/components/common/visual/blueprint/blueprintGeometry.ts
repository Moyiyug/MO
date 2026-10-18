/** 蓝图风格装饰用的纯几何函数：确定性（无 Math.random），便于测试与稳定渲染。 */

export interface AxisTick {
  /** 沿轴线的偏移（像素，相对原点；可为负） */
  offset: number
  major: boolean
  /** 仅主刻度有标签，例如 Y2 / -Y3 */
  label?: string
}

export interface AxisTickOptions {
  /** 原点两侧各自的长度 */
  halfLength: number
  /** 相邻刻度间距 */
  step: number
  /** 每隔几个刻度为主刻度 */
  majorEvery?: number
  /** 标签前缀，例如 'Y' */
  prefix?: string
}

export function buildAxisTicks({
  halfLength,
  step,
  majorEvery = 2,
  prefix = 'Y',
}: AxisTickOptions): AxisTick[] {
  if (step <= 0 || halfLength <= 0) return []
  const count = Math.floor(halfLength / step)
  const ticks: AxisTick[] = []
  for (let i = -count; i <= count; i += 1) {
    if (i === 0) continue
    const major = Math.abs(i) % majorEvery === 0
    const n = Math.abs(i) / majorEvery
    ticks.push({
      offset: i * step,
      major,
      label: major ? `${i < 0 ? '-' : ''}${prefix}${n}` : undefined,
    })
  }
  return ticks
}

/** mulberry32：小而稳定的种子伪随机数。 */
export function seededRandom(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export type MosaicTone = 'ink' | 'cobalt' | 'paper' | 'mist' | 'red'

export interface MosaicBlock {
  x: number
  y: number
  w: number
  h: number
  tone: MosaicTone
}

export interface MosaicOptions {
  seed: number
  cols: number
  rows: number
  cell: number
  /** 0–1：出现色块的比例 */
  density?: number
  /** 0–1：蓝色相对黑色的占比 */
  cobaltRatio?: number
  /** 出现红色小块的概率（很小），0 表示不出现 */
  redChance?: number
}

/**
 * 生成像素马赛克。越靠左/上的单元越稀疏（密度随 x 渐增），
 * 相邻同色块在行内合并为一条，减少 DOM 节点数。
 */
export function generateMosaic({
  seed,
  cols,
  rows,
  cell,
  density = 0.5,
  cobaltRatio = 0.4,
  redChance = 0.008,
}: MosaicOptions): MosaicBlock[] {
  const rand = seededRandom(seed)
  const blocks: MosaicBlock[] = []
  for (let r = 0; r < rows; r += 1) {
    let run: MosaicBlock | null = null
    for (let c = 0; c < cols; c += 1) {
      const gradient = cols > 1 ? 0.35 + 0.65 * (c / (cols - 1)) : 1
      const roll = rand()
      let tone: MosaicTone | null = null
      if (roll < density * gradient) {
        const pick = rand()
        if (redChance > 0 && pick < redChance) tone = 'red'
        else if (pick < cobaltRatio) tone = 'cobalt'
        else if (pick < 0.8) tone = 'ink'
        else tone = 'mist'
      }
      if (tone && run && run.tone === tone && run.x + run.w === c * cell) {
        run.w += cell
      } else {
        if (run) blocks.push(run)
        run = tone ? { x: c * cell, y: r * cell, w: cell, h: cell, tone } : null
      }
    }
    if (run) blocks.push(run)
  }
  return blocks
}

export const MOSAIC_TONE_FILL: Record<MosaicTone, string> = {
  ink: '#0f1722',
  cobalt: '#2F4FD0',
  paper: '#ffffff',
  mist: '#b9bcc4',
  red: '#d6332b',
}

/** 同心圆半径序列。 */
export function concentricRadii(count: number, innerRadius: number, gap: number): number[] {
  return Array.from({ length: Math.max(0, count) }, (_, i) => innerRadius + i * gap)
}
