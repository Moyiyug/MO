import { memo, useMemo } from 'react'

import angelUrl from '@/assets/welcome/angel.webp'
import handUrl from '@/assets/welcome/hand-branch.webp'
import inkUrl from '@/assets/welcome/ink-grain.webp'
import marbleUrl from '@/assets/welcome/marble-ridge.webp'

import { CHAPTER_POSES } from './chapterPose'
import type { WelcomeChapterIndex } from './useWelcomeProgress'

const COBALT = '#2F4FD0'
const INK = '#0f1722'

/** 原创素材的原始像素尺寸（见 apps/web/src/assets/welcome）。 */
const ANGEL = { w: 1140, h: 646, x: 742, y: 215, scale: 0.72, shoulder: { x: 570, y: 205 } }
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

function seeded(i: number) {
  const s = Math.sin(i * 127.1 + 311.7) * 43758.5453
  return s - Math.floor(s)
}

const PLATE = { cols: 14, rows: 15, cell: 24, x: 982, y: 215 }

/** 黑蓝像素马赛克衬底：小面积（≤150 格），分钴蓝/黑两组，章节切换时互换主色。 */
function PlateMosaic({ dx, dy, cobalt, ink }: { dx: number; dy: number; cobalt: number; ink: number }) {
  const cells = useMemo(() => {
    const out: Array<{ x: number; y: number; kind: 'c' | 'k' }> = []
    for (let r = 0; r < PLATE.rows; r += 1) {
      for (let c = 0; c < PLATE.cols; c += 1) {
        const i = r * PLATE.cols + c
        // 越靠边越稀疏，形成像素化的渐隐边缘
        const edge = Math.min(c, PLATE.cols - 1 - c, r, PLATE.rows - 1 - r)
        const keep = edge >= 3 || seeded(i) < 0.28 + edge * 0.24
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
    </g>
  )
})

/** 前景：碎片羽翼天使（左右羽翼可单独张合）+ 手与枝杈。 */
export const WelcomeFigure = memo(function WelcomeFigure({ activeChapter }: { activeChapter: WelcomeChapterIndex }) {
  const pose = CHAPTER_POSES[activeChapter]
  const { shoulder: s } = ANGEL
  const wing = (side: -1 | 1) => (
    <Pivot
      cx={s.x}
      cy={s.y}
      transform={`rotate(${side * pose.wingDroop}deg) scale(${pose.wingScale})`}
    >
      <image
        data-wing={side === -1 ? 'left' : 'right'}
        href={angelUrl}
        width={ANGEL.w}
        height={ANGEL.h}
        clipPath={side === -1 ? 'url(#mo-wing-l)' : 'url(#mo-wing-r)'}
      />
    </Pivot>
  )
  return (
    <g data-testid="welcome-figure" data-chapter={activeChapter}>
      <defs>
        <clipPath id="mo-wing-l"><rect x={0} y={0} width={s.x - 50} height={ANGEL.h} /></clipPath>
        <clipPath id="mo-wing-r"><rect x={s.x + 50} y={0} width={ANGEL.w} height={ANGEL.h} /></clipPath>
        <clipPath id="mo-wing-body"><rect x={s.x - 130} y={0} width={260} height={ANGEL.h} /></clipPath>
      </defs>
      <g
        className="mo-fig-shadow mo-fig-move"
        style={{ opacity: pose.angelOpacity }}
        transform={`translate(${ANGEL.x} ${ANGEL.y}) scale(${ANGEL.scale})`}
        data-testid="fig-angel"
      >
        {wing(-1)}
        {wing(1)}
        <image data-wing="body" href={angelUrl} width={ANGEL.w} height={ANGEL.h} clipPath="url(#mo-wing-body)" />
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
      </g>
    </g>
  )
})
