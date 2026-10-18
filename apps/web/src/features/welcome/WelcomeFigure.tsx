import { memo, useMemo } from 'react'

import handUrl from '@/assets/welcome/hand-branch.webp'
import inkUrl from '@/assets/welcome/ink-grain.webp'
import marbleUrl from '@/assets/welcome/marble-ridge.webp'

import { CHAPTER_POSES } from './chapterPose'
import type { WelcomeChapterIndex } from './useWelcomeProgress'

const COBALT = '#2F4FD0'
const INK = '#0f1722'

/** 原创素材的原始像素尺寸（见 apps/web/src/assets/welcome）。 */
const HAND = { w: 536, h: 500, scale: 0.8 }

/** 以 (cx,cy) 为枢轴做 CSS transition（SVG 里 transform-origin 不可靠，故用平移包裹）。 */
function Pivot({
  cx,
  cy,
  transform,
  opacity,
  children,
}: {
  cx: number
  cy: number
  transform: string
  opacity?: number
  children: React.ReactNode
}) {
  return (
    <g transform={`translate(${cx} ${cy})`}>
      <g className="mo-fig-move" style={{ transform, opacity }}>
        <g transform={`translate(${-cx} ${-cy})`}>{children}</g>
      </g>
    </g>
  )
}

function hexPoints(r: number) {
  return Array.from({ length: 6 }, (_, i) => {
    const a = (Math.PI / 3) * i + Math.PI / 6
    return `${Math.round(r * Math.cos(a) * 10) / 10},${Math.round(r * Math.sin(a) * 10) / 10}`
  }).join(' ')
}

function seeded(i: number) {
  const s = Math.sin(i * 127.1 + 311.7) * 43758.5453
  return s - Math.floor(s)
}

const PLATE = { cols: 6, rows: 7, cell: 22, x: 1100, y: 330 }
const CORNER = { cols: 3, rows: 3, cell: 20, x: 1020, y: 720 }

/** 黑蓝像素马赛克衬底：小面积（≤60 格），分钴蓝/黑两组，章节切换时互换主色。 */
function PlateMosaic({ dx, dy, cobalt, ink }: { dx: number; dy: number; cobalt: number; ink: number }) {
  const cells = useMemo(() => {
    const out: Array<{ x: number; y: number; kind: 'c' | 'k' }> = []
    for (let r = 0; r < PLATE.rows; r += 1) {
      for (let c = 0; c < PLATE.cols; c += 1) {
        const i = r * PLATE.cols + c
        // 越靠边越稀疏，形成像素化的渐隐边缘
        const edge = Math.min(c, PLATE.cols - 1 - c, r, PLATE.rows - 1 - r)
        const keep = edge >= 2 || seeded(i) < 0.2 + edge * 0.25
        if (!keep) continue
        const kind = (c * 0.7 + r * 0.45 + seeded(i + 99) * 5) % 7 < 3.4 ? 'c' : 'k'
        out.push({ x: c * PLATE.cell, y: r * PLATE.cell, kind })
      }
    }
    return out
  }, [])
  return (
    <g data-testid="plate-mosaic" transform={`translate(${PLATE.x} ${PLATE.y})`}>
      <g className="mo-fig-move" style={{ transform: `translate(${dx}px, ${dy}px)` }}>
        <g className="mo-fig-move" data-kind="cobalt" style={{ opacity: cobalt }} fill={COBALT}>
          {cells.filter((c) => c.kind === 'c').map((c) => (
            <rect key={`${c.x}-${c.y}`} x={c.x} y={c.y} width={PLATE.cell - 1} height={PLATE.cell - 1} />
          ))}
        </g>
        <g className="mo-fig-move" data-kind="ink" style={{ opacity: ink }} fill={INK}>
          {cells.filter((c) => c.kind === 'k').map((c) => (
            <rect key={`${c.x}-${c.y}`} x={c.x} y={c.y} width={PLATE.cell - 1} height={PLATE.cell - 1} />
          ))}
        </g>
      </g>
    </g>
  )
}

/** 底层：蓝白流纹山（上下镜像）、边角泼墨、黑蓝马赛克衬底。 */
export const WelcomeBackdropArt = memo(function WelcomeBackdropArt({ activeChapter }: { activeChapter: WelcomeChapterIndex }) {
  const pose = CHAPTER_POSES[activeChapter]
  return (
    <g data-testid="welcome-backdrop-art" data-chapter={activeChapter}>
      <defs>
        <linearGradient id="mo-art-fade" gradientUnits="userSpaceOnUse" x1="560" y1="0" x2="900" y2="0">
          <stop offset="0" stopColor="#fff" stopOpacity="0" />
          <stop offset="1" stopColor="#fff" stopOpacity="1" />
        </linearGradient>
        <mask id="mo-art-fade-mask" maskUnits="userSpaceOnUse" x="0" y="-400" width="1600" height="1400">
          <rect x="0" y="-400" width="1600" height="1400" fill="url(#mo-art-fade)" />
        </mask>
        <radialGradient id="mo-ink-edge" gradientUnits="userSpaceOnUse" cx="1200" cy="450" r="820" gradientTransform="translate(0 0)">
          <stop offset="0.55" stopColor="#fff" stopOpacity="0" />
          <stop offset="0.9" stopColor="#fff" stopOpacity="1" />
        </radialGradient>
        <mask id="mo-ink-mask" maskUnits="userSpaceOnUse" x="700" y="0" width="900" height="900">
          <rect x="700" y="0" width="900" height="900" fill="url(#mo-ink-edge)" />
        </mask>
      </defs>
      <g mask="url(#mo-art-fade-mask)">
        {/* 上下镜像的副本：随章节逐渐显现 */}
        <Pivot cx={1150} cy={0} transform={`scaleY(-1) scale(${pose.ridgeScale})`} opacity={pose.ridgeMirror * 0.8}>
          <image href={marbleUrl} x={510} y={-300} width={1280} height={720} preserveAspectRatio="xMidYMax meet" />
        </Pivot>
        <Pivot cx={1150} cy={900} transform={`translate(0px, ${pose.ridgeShift}px) scale(${pose.ridgeScale})`}>
          <image href={marbleUrl} x={510} y={190} width={1280} height={720} preserveAspectRatio="xMidYMax meet" />
        </Pivot>
      </g>
      <g mask="url(#mo-ink-mask)" opacity={0.85}>
        <image href={inkUrl} x={640} y={-10} width={1000} height={920} preserveAspectRatio="xMidYMid slice" />
      </g>
      <PlateMosaic {...pose.plate} />
      <g data-testid="corner-mosaic" transform={`translate(${CORNER.x} ${CORNER.y})`}>
        {[[0,0,'c'],[1,0,'k'],[1,1,'c'],[2,2,'k']].map(([c,r,k]) => (
          <rect key={`${c}${r}`} x={Number(c) * CORNER.cell} y={Number(r) * CORNER.cell} width={CORNER.cell - 1} height={CORNER.cell - 1} fill={k === 'c' ? COBALT : INK} opacity={0.9} />
        ))}
      </g>
    </g>
  )
})

const CENTER = { x: 1152, y: 450 }

/** 中心主视觉：蜂窝六边形阵列（蓝/黑换色）+ 放射白色刀刃碎片 + 悬浮白色棱柱，随章节展开、旋转、换色。 */
function CenterArt({ pose }: { pose: (typeof CHAPTER_POSES)[WelcomeChapterIndex] }) {
  const open = pose.shardOpen
  const R = 46
  const step = Math.sqrt(3) * R + 3
  const hexes = useMemo(() => {
    const out: Array<{ x: number; y: number; k: 'c' | 'k' | 'w' }> = [{ x: 0, y: 0, k: 'w' }]
    for (let i = 0; i < 6; i += 1) {
      const a = (Math.PI / 3) * i
      out.push({ x: Math.cos(a) * step, y: Math.sin(a) * step, k: i % 2 ? 'c' : 'k' })
    }
    for (let i = 0; i < 6; i += 2) {
      const a = (Math.PI / 3) * i + Math.PI / 6
      out.push({ x: Math.cos(a) * step * 1.732, y: Math.sin(a) * step * 1.732, k: i % 4 ? 'k' : 'c' })
    }
    return out
  }, [step])
  const blades = Array.from({ length: 8 }, (_, i) => i)
  const hexOpacity = (k: 'c' | 'k' | 'w', cobalt: number, ink: number) => (k === 'c' ? cobalt : k === 'k' ? ink : 1)
  return (
    <g data-testid="center-art" transform={`translate(${CENTER.x} ${CENTER.y})`}>
      <g data-testid="hex-array" className="mo-fig-move" style={{ transform: `rotate(${pose.nodeTurn * 0.5}deg) scale(${0.8 + 0.25 * open})` }}>
        {hexes.map((h, i) => (
          <polygon
            key={i}
            className="mo-fig-move"
            points={hexPoints(R)}
            transform={`translate(${h.x} ${h.y})`}
            fill={h.k === 'c' ? COBALT : h.k === 'k' ? INK : '#fff'}
            stroke={h.k === 'w' ? COBALT : 'none'}
            strokeWidth={1.4}
            style={{ opacity: hexOpacity(h.k, pose.plate.cobalt, pose.plate.ink) * 0.92 }}
          />
        ))}
      </g>
      <g className="mo-fig-shadow" data-testid="blades">
        {blades.map((i) => {
          const len = (i % 2 ? 190 : 260) * (0.4 + 0.6 * open) * pose.wingScale
          const w = i % 2 ? 9 : 13
          return (
            <g key={i} className="mo-fig-move" data-blade={i}
              style={{ transform: `rotate(${i * 45 + 22 + open * 24}deg)`, transitionDelay: `${(i % 4) * 70}ms` }}>
              <polygon
                className="mo-fig-move"
                points={`40,${-w} ${40 + len},0 40,${w}`}
                fill="#fff"
                stroke={INK}
                strokeWidth={0.9}
                style={{ transitionDelay: `${(i % 4) * 70}ms` }}
              />
              <line x1={40} y1={0} x2={40 + len * 0.8} y2={0} stroke={INK} strokeOpacity={0.35} strokeWidth={0.7} />
            </g>
          )
        })}
      </g>
      <g data-testid="prism" className="mo-fig-move mo-fig-shadow" style={{ transform: `translate(0px, ${-pose.shardLift}px)` }}>
        <polygon points="0,-46 40,-23 0,0 -40,-23" fill="#fff" stroke={INK} strokeWidth={1.1} />
        <polygon points="-40,-23 0,0 0,46 -40,23" fill="#dfe6fb" stroke={INK} strokeWidth={1.1} />
        <polygon points="40,-23 0,0 0,46 40,23" fill={COBALT} stroke={INK} strokeWidth={1.1} style={{ opacity: 0.6 + 0.4 * open }} />
        <path d="M0,-46 L0,-8" stroke={COBALT} strokeWidth={0.8} />
      </g>
    </g>
  )
}

/** 前景：中心几何主视觉 + 手与枝杈（手托六边形）。 */
export const WelcomeFigure = memo(function WelcomeFigure({ activeChapter }: { activeChapter: WelcomeChapterIndex }) {
  const pose = CHAPTER_POSES[activeChapter]
  return (
    <g data-testid="welcome-figure" data-chapter={activeChapter}>
      <g data-testid="fig-angel" style={{ opacity: pose.angelOpacity }}>
        <CenterArt pose={pose} />
      </g>
      <g
        data-testid="fig-hand"
        className="mo-fig-move mo-fig-shadow"
        style={{
          transform: `translate(${pose.hand.x}px, ${pose.hand.y}px) rotate(${pose.hand.tilt}deg)`,
          opacity: pose.hand.opacity,
        }}
      >
        <image href={handUrl} width={HAND.w * HAND.scale} height={HAND.h * HAND.scale} />
        {/* 手托着的节点：填充度与旋转随章节增加 */}
        <g transform={`translate(${HAND.w * HAND.scale * 0.6} ${HAND.h * HAND.scale * 0.06})`} data-testid="hand-node">
          <g className="mo-fig-move" style={{ transform: `rotate(${pose.nodeTurn}deg)` }}>
            <polygon points={hexPoints(28)} fill="#fff" stroke={COBALT} strokeWidth={1.8} />
            <polygon className="mo-fig-move" points={hexPoints(28)} fill={COBALT} style={{ fillOpacity: pose.nodeFill }} stroke="none" />
            <polygon points={hexPoints(16)} fill="none" stroke={COBALT} strokeWidth={1} />
          </g>
        </g>
      </g>
    </g>
  )
})
