import { useMemo } from 'react'

import {
  ConcentricArcs,
  CoordinateAxes,
  MosaicBlocks,
  TagLabel,
} from '@/components/common/visual/blueprint'

import { buildBranches, buildWing } from './lineArt'
import type { WelcomeChapterIndex } from './useWelcomeProgress'

const COBALT = '#2F4FD0'
const INK = '#0f1722'

/** 四个章节对应的"操作卡"：与流程图节点同形（黑色顶部小标签 + 六边形）。 */
const CARDS = [
  { x: 930, y: 176, tab: '步骤 01', label: '定义问题' },
  { x: 1300, y: 262, tab: '步骤 02', label: '追溯证据' },
  { x: 1236, y: 650, tab: '步骤 03', label: '受控执行' },
  { x: 880, y: 690, tab: '步骤 04', label: '版本结论' },
] as const

const ORIGIN = { x: 1100, y: 470 }

interface WelcomeBlueprintProps {
  activeChapter?: WelcomeChapterIndex
  reducedMotion?: boolean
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

/**
 * 欢迎页的装饰层：灰白噪点画布之上的钴蓝坐标线、同心圆、像素马赛克、
 * 白色线稿（羽翼 + 枝杈）与小操作卡。全部为原创的程序化 SVG，aria-hidden。
 */
export default function WelcomeBlueprint({ activeChapter = 0, reducedMotion = false }: WelcomeBlueprintProps) {
  const branches = useMemo(
    () => [
      ...buildBranches({ seed: 11, x: 1600, y: 40, angle: 160, length: 150 }),
      ...buildBranches({ seed: 29, x: 700, y: 900, angle: -70, length: 120, maxDepth: 3 }),
    ],
    [],
  )
  const wings = useMemo(
    () => [
      ...buildWing(ORIGIN.x, ORIGIN.y - 30, -1, 9, 300),
      ...buildWing(ORIGIN.x, ORIGIN.y - 30, 1, 9, 360),
    ],
    [],
  )

  return (
    <div
      className="mo-bp-stage"
      data-testid="welcome-blueprint"
      data-reduced-motion={reducedMotion ? 'true' : 'false'}
      aria-hidden="true"
    >
      <svg
        className="mo-bp-svg"
        viewBox="0 0 1600 900"
        preserveAspectRatio="xMaxYMid slice"
        focusable="false"
      >
        <g className="mo-bp-layer" style={{ '--mo-bp-delay': '0ms' } as React.CSSProperties}>
          <MosaicBlocks x={780} y={28} seed={42} cols={40} rows={13} cell={20} density={0.5} cobaltRatio={0.38} glitch />
          <MosaicBlocks x={1140} y={640} seed={7} cols={23} rows={12} cell={20} density={0.42} cobaltRatio={0.7} redChance={0} />
        </g>

        <g className="mo-bp-layer" style={{ '--mo-bp-delay': '120ms' } as React.CSSProperties} opacity={0.75}>
          <CoordinateAxes cx={ORIGIN.x} cy={ORIGIN.y} halfWidth={520} halfHeight={420} step={40} />
          <ConcentricArcs cx={ORIGIN.x} cy={ORIGIN.y} count={5} innerRadius={64} gap={52} />
        </g>

        <g className="mo-bp-layer" style={{ '--mo-bp-delay': '240ms' } as React.CSSProperties}>
          {wings.map((f, i) => (
            <polygon key={i} points={f.points} fill="#fff" fillOpacity={0.88} stroke={INK} strokeOpacity={0.7} strokeWidth={0.8} strokeLinejoin="miter" />
          ))}
          {branches.map((s, i) => (
            <g key={i}>
              <line x1={s.x1} y1={s.y1} x2={s.x2} y2={s.y2} stroke="#fff" strokeWidth={Math.max(1.5, 5 - s.depth)} strokeLinecap="round" />
              <line x1={s.x1} y1={s.y1} x2={s.x2} y2={s.y2} stroke={INK} strokeOpacity={0.75} strokeWidth={0.8} />
            </g>
          ))}
          <polygon points="1100,420 1124,445 1124,495 1100,520 1076,495 1076,445" fill="#fff" stroke={INK} strokeWidth={1} />
          <circle cx={ORIGIN.x} cy={ORIGIN.y} r={5} fill={COBALT} />
          <rect x={ORIGIN.x + 52} y={ORIGIN.y - 118} width={7} height={7} fill="#d6332b" />
        </g>

        <g className="mo-bp-layer" style={{ '--mo-bp-delay': '360ms' } as React.CSSProperties}>
          {CARDS.map((c, i) => (
            <line key={`l${c.tab}`} x1={ORIGIN.x} y1={ORIGIN.y} x2={c.x + 75} y2={c.y + 26} stroke={COBALT} strokeWidth={1} strokeDasharray={i % 2 ? '3 5' : undefined} opacity={0.8} />
          ))}
          {CARDS.map((c, i) => (
            <OperationCard key={c.tab} {...c} active={activeChapter === i} />
          ))}
          <TagLabel x={ORIGIN.x + 10} y={ORIGIN.y - 424} text="Z AXIS" variant="solid" />
          <TagLabel x={ORIGIN.x - 170} y={ORIGIN.y - 196} text="A1" />
          <TagLabel x={ORIGIN.x - 235} y={ORIGIN.y - 140} text="A2" />
          <TagLabel x={ORIGIN.x + 292} y={ORIGIN.y - 60} text="A3" />
          <TagLabel x={ORIGIN.x + 300} y={ORIGIN.y + 120} text="N-47" />
        </g>
      </svg>
      {reducedMotion ? null : <span className="mo-bp-scan" />}
    </div>
  )
}
