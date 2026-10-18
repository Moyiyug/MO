import { useEffect, useMemo, useState } from 'react'

import {
  ConcentricArcs,
  CoordinateAxes,
  TagLabel,
} from '@/components/common/visual/blueprint'

import { CHAPTER_POSES } from './chapterPose'
import { buildBranches } from './lineArt'
import { WelcomeBackdropArt, WelcomeFigure } from './WelcomeFigure'
import type { WelcomeChapterIndex } from './useWelcomeProgress'

const COBALT = '#2F4FD0'
const INK = '#0f1722'

/** 四个章节对应的"操作卡"：与流程图节点同形（黑色顶部小标签 + 六边形）。 */
const CARDS = [
  { x: 930, y: 150, tab: '步骤 01', label: '定义问题' },
  { x: 1380, y: 300, tab: '步骤 02', label: '追溯证据' },
  { x: 1190, y: 716, tab: '步骤 03', label: '受控执行' },
  { x: 860, y: 690, tab: '步骤 04', label: '版本结论' },
] as const

const ORIGIN = { x: 1150, y: 470 }

interface WelcomeBlueprintProps {
  activeChapter?: WelcomeChapterIndex
  reducedMotion?: boolean
  chapterProgress?: number
}

function hexPoints(cx: number, cy: number, r: number) {
  return Array.from({ length: 6 }, (_, i) => {
    const a = (Math.PI / 3) * i + Math.PI / 6
    return `${Math.round((cx + r * Math.cos(a)) * 10) / 10},${Math.round((cy + r * Math.sin(a)) * 10) / 10}`
  }).join(' ')
}

function OperationCard({
  x,
  y,
  tab,
  label,
  active,
}: {
  x: number
  y: number
  tab: string
  label: string
  active: boolean
}) {
  return (
    <g className="mo-bp-card" data-active={active ? 'true' : 'false'} transform={`translate(${x} ${y})`}>
      <rect x={4} y={5} width={150} height={52} fill={INK} opacity={0.16} />
      <rect width={150} height={52} fill="#fff" stroke={INK} />
      <rect width={150} height={18} fill={active ? COBALT : INK} />
      <text x={7} y={13} fontSize={12} fill="#fff" fontFamily="var(--mo-font-mono)">
        {tab}
      </text>
      <polygon points="30,24 42,24 48,36 42,48 30,48 24,36" transform="translate(-6 0)" fill={active ? COBALT : '#fff'} stroke={COBALT} strokeWidth={1.5} />
      <text x={52} y={41} fontSize={14} fontWeight={700} fill={INK}>
        {label}
      </text>
    </g>
  )
}

const MINI_NODES = [
  { x: 28, y: 70 },
  { x: 78, y: 44 },
  { x: 78, y: 98 },
  { x: 130, y: 70 },
  { x: 184, y: 70 },
] as const
const MINI_EDGES: ReadonlyArray<readonly [number, number]> = [
  [0, 1],
  [0, 2],
  [1, 3],
  [2, 3],
  [3, 4],
]

/** 悬浮的迷你流程图：六边形节点 + 细线，示意产品的核心工作流视图。 */
function MiniFlowPreview({ x, y, done, label }: { x: number; y: number; done: number; label: string }) {
  return (
    <g className="mo-bp-mini" transform={`translate(${x} ${y})`}>
      <rect x={5} y={6} width={228} height={150} fill={INK} opacity={0.14} />
      <rect width={228} height={150} fill="#fff" stroke={INK} />
      <rect width={228} height={18} fill={INK} />
      <text x={7} y={13} fontSize={12} fill="#fff" fontFamily="var(--mo-font-mono)">
        FLOW / 工作流预览
      </text>
      <g transform="translate(8 18)">
        {MINI_EDGES.map(([a, b]) => (
          <line key={`${a}-${b}`} className="mo-fig-move" x1={MINI_NODES[a].x} y1={MINI_NODES[a].y} x2={MINI_NODES[b].x} y2={MINI_NODES[b].y} stroke={COBALT} strokeWidth={Math.max(a, b) < done ? 2 : 1} strokeOpacity={Math.max(a, b) < done ? 1 : 0.45} />
        ))}
        {MINI_NODES.map((n, i) => (
          <polygon key={i} points={hexPoints(n.x, n.y, 13)} className="mo-fig-move" fill={i < done ? COBALT : '#fff'} stroke={COBALT} strokeWidth={1.5} />
        ))}
      </g>
      <text key={done} className="mo-fig-readout" x={8} y={143} fontSize={12} fill={INK} fontFamily="var(--mo-font-mono)">
        {done} / 5 · {label}
      </text>
    </g>
  )
}

const STRIP = ['证据', '执行', '版本'] as const

/** 右下角三个小图标条：六边形图标 + 黑色斜切标签。 */
function BottomStrip() {
  return (
    <g data-testid="bp-strip" transform="translate(1262 806)">
      {STRIP.map((label, i) => (
        <g key={label} transform={`translate(${i * 104} 0)`}>
          <polygon points="30,0 44,0 51,13 44,26 30,26 23,13" transform="translate(-4 0)" fill="#fff" stroke={COBALT} strokeWidth={1.5} />
          <circle cx={36} cy={13} r={4} fill={i === 1 ? COBALT : INK} />
          <polygon points="0,34 92,34 100,56 -6,56" fill={INK} />
          <text x={44} y={50} fontSize={12} fill="#fff" textAnchor="middle">
            {label}
          </text>
        </g>
      ))}
    </g>
  )
}

/** 一圈圈带刻度的标尺边（纯装饰）。 */
function Ruler({ x1, y1, x2, y2, vertical = false }: { x1: number; y1: number; x2: number; y2: number; vertical?: boolean }) {
  const len = vertical ? y2 - y1 : x2 - x1
  const ticks = Array.from({ length: Math.floor(len / 20) + 1 }, (_, i) => i)
  return (
    <g stroke={COBALT} strokeWidth={1} fill="none" opacity={0.85}>
      <line x1={x1} y1={y1} x2={x2} y2={y2} />
      {ticks.map((i) => {
        const major = i % 5 === 0
        const o = i * 20
        return vertical ? (
          <line key={i} x1={x1} x2={x1 - (major ? 12 : 6)} y1={y1 + o} y2={y1 + o} />
        ) : (
          <line key={i} x1={x1 + o} x2={x1 + o} y1={y1} y2={y1 + (major ? 12 : 6)} />
        )
      })}
    </g>
  )
}

/**
 * 欢迎页的装饰层：灰白噪点画布之上的钴蓝大色块、坐标线、同心圆、标尺、
 * 白色线稿（羽翼 + 枝杈）、操作卡与迷你流程图。马赛克只在角落少量点缀。
 * 全部为原创的程序化 SVG，aria-hidden。
 */
function useNarrow() {
  const [narrow, setNarrow] = useState(false)
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia('(max-width: 767px)')
    const sync = () => setNarrow(mq.matches)
    sync()
    mq.addEventListener?.('change', sync)
    return () => mq.removeEventListener?.('change', sync)
  }, [])
  return narrow
}

/** 以 (cx,cy) 为枢轴，用 CSS transition 做旋转/缩放。 */
function Pivot({ cx, cy, rotate = 0, scale = 1, children }: { cx: number; cy: number; rotate?: number; scale?: number; children: React.ReactNode }) {
  return (
    <g transform={`translate(${cx} ${cy})`}>
      <g className="mo-fig-move" style={{ transform: `rotate(${rotate}deg) scale(${scale})` }}>
        <g transform={`translate(${-cx} ${-cy})`}>{children}</g>
      </g>
    </g>
  )
}

export default function WelcomeBlueprint({ activeChapter = 0, reducedMotion = false, chapterProgress = 0 }: WelcomeBlueprintProps) {
  const narrow = useNarrow()
  const pose = CHAPTER_POSES[activeChapter]
  const progress = Math.min(1, Math.max(0, Number.isFinite(chapterProgress) ? chapterProgress : 0))
  const branches = useMemo(
    () => [
      ...buildBranches({ seed: 11, x: 1600, y: 70, angle: 160, length: 150 }),
      ...buildBranches({ seed: 29, x: 700, y: 900, angle: -70, length: 120, maxDepth: 3 }),
    ],
    [],
  )

  return (
    <div
      className="mo-bp-stage"
      data-testid="welcome-blueprint"
      data-reduced-motion={reducedMotion ? 'true' : 'false'}
      data-narrow={narrow ? 'true' : 'false'}
      data-chapter={activeChapter}
      aria-hidden="true"
    >
      <svg
        className="mo-bp-svg"
        viewBox={narrow ? '700 90 800 810' : '0 0 1600 900'}
        preserveAspectRatio={narrow ? 'xMidYMax meet' : 'xMaxYMid slice'}
        focusable="false"
      >
        {/* 层 -1：蓝白流纹山 / 泼墨 / 黑蓝马赛克衬底（原创位图素材，webp） */}
        <WelcomeBackdropArt activeChapter={activeChapter} />

        {/* 层 0：半透明扇形与斜切带 */}
        <g className="mo-bp-layer" style={{ '--mo-bp-delay': '0ms' } as React.CSSProperties}>
          <Pivot cx={ORIGIN.x} cy={ORIGIN.y} rotate={pose.sectorRotate} scale={pose.sectorScale}>
          <path
            data-testid="bp-sector"
            d={`M ${ORIGIN.x} ${ORIGIN.y} L ${ORIGIN.x - 330} ${ORIGIN.y - 400} A 520 520 0 0 1 ${ORIGIN.x + 330} ${ORIGIN.y - 400} Z`}
            fill={COBALT}
            fillOpacity={0.07}
          />
          </Pivot>
          <polygon data-testid="bp-band" points="1040,0 1240,0 1600,420 1600,560" fill={COBALT} fillOpacity={0.1} />
          <polygon points="1262,0 1276,0 1600,380 1600,398" fill={INK} fillOpacity={0.85} />
        </g>

        {/* 层 1：标尺、坐标轴、同心圆、旋转虚线弧 */}
        <g className="mo-bp-layer" style={{ '--mo-bp-delay': '120ms' } as React.CSSProperties}>
          <Ruler x1={720} y1={52} x2={1560} y2={52} />
          <Ruler x1={1566} y1={92} x2={1566} y2={620} vertical />
          <polygon data-testid="bp-progress" className="mo-fig-slide" points="1574,0 1590,-6 1590,6" fill={COBALT} style={{ transform: `translateY(${Math.round(92 + progress * 528)}px)` }} />
          <g opacity={0.75}>
            <CoordinateAxes cx={ORIGIN.x} cy={ORIGIN.y} halfWidth={520} halfHeight={400} step={40} />
            <Pivot cx={ORIGIN.x} cy={ORIGIN.y} scale={pose.ringScale}>
              <ConcentricArcs cx={ORIGIN.x} cy={ORIGIN.y} count={5} innerRadius={64} gap={52} />
            </Pivot>
          </g>
          <g className="mo-bp-spin" data-testid="bp-spin">
            <circle cx={ORIGIN.x} cy={ORIGIN.y} r={344} fill="none" stroke={COBALT} strokeWidth={1.5} strokeDasharray="46 18 4 18" />
            <rect x={ORIGIN.x + 340} y={ORIGIN.y - 4} width={8} height={8} fill={INK} />
          </g>
          {CARDS.map((c, i) => (
            <line key={`l${c.tab}`} x1={ORIGIN.x} y1={ORIGIN.y} x2={c.x + 75} y2={c.y + 26} stroke={COBALT} strokeWidth={1} strokeDasharray={i % 2 ? '3 5' : undefined} opacity={0.8} />
          ))}
          <g stroke={INK} strokeWidth={1} fill="none">
            <line x1={ORIGIN.x - 34} y1={ORIGIN.y} x2={ORIGIN.x - 12} y2={ORIGIN.y} />
            <line x1={ORIGIN.x + 12} y1={ORIGIN.y} x2={ORIGIN.x + 34} y2={ORIGIN.y} />
            <line x1={ORIGIN.x} y1={ORIGIN.y - 34} x2={ORIGIN.x} y2={ORIGIN.y - 12} />
            <line x1={ORIGIN.x} y1={ORIGIN.y + 12} x2={ORIGIN.x} y2={ORIGIN.y + 34} />
            <circle cx={ORIGIN.x} cy={ORIGIN.y} r={18} />
          </g>
        </g>

        {/* 层 2：白色线稿（羽翼 + 覆羽 + 枝杈）与中心六边形 */}
        <g className="mo-bp-layer" style={{ '--mo-bp-delay': '240ms' } as React.CSSProperties}>
          <WelcomeFigure activeChapter={activeChapter} />
          {branches.map((s, i) => (
            <g key={i}>
              <line x1={s.x1} y1={s.y1} x2={s.x2} y2={s.y2} stroke="#fff" strokeWidth={Math.max(1.5, 5 - s.depth)} strokeLinecap="round" />
              <line x1={s.x1} y1={s.y1} x2={s.x2} y2={s.y2} stroke={INK} strokeOpacity={0.75} strokeWidth={0.8} />
            </g>
          ))}
          <rect x={ORIGIN.x + 52} y={ORIGIN.y - 118} width={7} height={7} fill="#d6332b" />
        </g>

        {/* 层 3：连线、操作卡、迷你流程图、标签与角落坐标 */}
        <g className="mo-bp-layer" style={{ '--mo-bp-delay': '360ms' } as React.CSSProperties}>
          {CARDS.map((c, i) => (
            <OperationCard key={c.tab} {...c} active={activeChapter === i} />
          ))}
          <MiniFlowPreview x={1330} y={84} done={pose.flowDone} label={pose.flowLabel} />
          <BottomStrip />
          <TagLabel x={ORIGIN.x + 10} y={ORIGIN.y - 424} text="Z AXIS" variant="solid" />
          <TagLabel x={ORIGIN.x - 170} y={ORIGIN.y - 196} text="A1" />
          <TagLabel x={ORIGIN.x - 235} y={ORIGIN.y - 140} text="A2" />
          <TagLabel x={ORIGIN.x + 250} y={ORIGIN.y - 150} text="A3" />
          <TagLabel x={ORIGIN.x + 300} y={ORIGIN.y + 150} text="N-47" />
          <g fontSize={12} fontFamily="var(--mo-font-mono)" fill={INK}>
            <text x={1560} y={30} textAnchor="end">MO / BLUEPRINT 07</text>
            <text x={1260} y={884}>X 047.12 · Y 118.30</text>
            <text x={730} y={34}>R-01 → R-42</text>
            <text key={activeChapter} className="mo-fig-readout" x={ORIGIN.x - 330} y={ORIGIN.y + 112} data-testid="bp-readout">{pose.readout}</text>
          </g>
        </g>
      </svg>
      {reducedMotion ? null : <span className="mo-bp-scan" />}
    </div>
  )
}
