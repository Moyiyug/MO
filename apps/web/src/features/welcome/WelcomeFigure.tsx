import { memo, useMemo } from 'react'

import { buildLayeredWing } from './lineArt'
import { CHAPTER_POSES } from './chapterPose'
import type { WelcomeChapterIndex } from './useWelcomeProgress'

const COBALT = '#2F4FD0'
const INK = '#0f1722'

const FIGURE_ORIGIN = { x: 1100, y: 470 }
const SHOULDER_Y = -110

function hexPoints(r: number) {
  return Array.from({ length: 6 }, (_, i) => {
    const a = (Math.PI / 3) * i + Math.PI / 6
    return `${Math.round(r * Math.cos(a) * 10) / 10},${Math.round(r * Math.sin(a) * 10) / 10}`
  }).join(' ')
}

const ROW_DELAY = { primary: 0, secondary: 70, covert: 140 } as const

function Wing({ side, droop, scale }: { side: -1 | 1; droop: number; scale: number }) {
  const rows = useMemo(() => buildLayeredWing(side === 1 ? 372 : 336), [side])
  return (
    <g transform={`translate(0 ${SHOULDER_Y}) scale(${side} 1)`}>
      {rows.map(({ row, feathers }) => (
        <g
          key={row}
          className="mo-fig-move"
          data-row={row}
          style={{
            transform: `rotate(${droop}deg) scale(${scale})`,
            transitionDelay: `${ROW_DELAY[row]}ms`,
          }}
        >
          {feathers.map((f, i) => (
            <path
              key={i}
              d={f.d}
              transform={`translate(${f.x} ${f.y}) rotate(${f.rotate})`}
              fill={row === 'covert' ? COBALT : '#fff'}
              fillOpacity={row === 'covert' ? 0.16 : row === 'secondary' ? 0.94 : 0.88}
              stroke={row === 'covert' ? COBALT : INK}
              strokeOpacity={0.85}
              strokeWidth={0.9}
              strokeLinejoin="round"
            />
          ))}
          {/* 羽轴细线 */}
          {row === 'primary'
            ? feathers.map((f, i) => (
                <line key={`s${i}`} x1={6} y1={0} x2={f.len * 0.92} y2={0} transform={`translate(${f.x} ${f.y}) rotate(${f.rotate})`} stroke={INK} strokeOpacity={0.4} strokeWidth={0.6} />
              ))
            : null}
        </g>
      ))}
    </g>
  )
}

/** 原创天使半身像：头、光环、肩颈与衣褶，细线 + 白色填充。 */
function AngelBust({ haloScale, haloOpacity }: { haloScale: number; haloOpacity: number }) {
  return (
    <g data-testid="fig-angel">
      {/* 几何光轮 */}
      <g transform="translate(0 -170)">
        <g
          className="mo-fig-move"
          style={{ transform: `scale(${haloScale})`, opacity: haloOpacity }}
        >
          <circle r={46} fill="none" stroke={COBALT} strokeWidth={1.6} />
          <circle r={38} fill={COBALT} fillOpacity={0.07} stroke={COBALT} strokeWidth={0.8} />
          <g className="mo-fig-halo-spin">
            <polygon points={hexPoints(58)} fill="none" stroke={INK} strokeWidth={0.9} strokeDasharray="10 6" />
            {Array.from({ length: 12 }, (_, i) => (
              <line key={i} x1={0} y1={-64} x2={0} y2={i % 3 === 0 ? -76 : -70} transform={`rotate(${i * 30})`} stroke={COBALT} strokeWidth={1} />
            ))}
          </g>
        </g>
      </g>
      {/* 躯干与衣褶 */}
      <path
        d="M-9,-126 C-38,-122 -70,-114 -94,-94 C-108,-70 -108,0 -100,70 L100,70 C108,0 108,-70 94,-94 C70,-114 38,-122 9,-126 L0,-98 Z"
        fill="#fff"
        fillOpacity={0.96}
        stroke={INK}
        strokeWidth={1.2}
        strokeLinejoin="round"
      />
      <g fill="none" stroke={INK} strokeOpacity={0.75} strokeWidth={0.9} strokeLinecap="round">
        <path d="M-9,-126 L0,-98 L9,-126" />
        <path d="M-94,-94 C-50,-60 20,0 76,40" />
        <path d="M-100,-62 C-54,-34 20,26 70,70" />
        <path d="M-56,-104 C-44,-40 -54,20 -48,70" />
        <path d="M56,-104 C44,-40 54,20 48,70" />
        <path d="M-22,-94 C-14,-40 -20,20 -14,70" />
        <path d="M22,-94 C14,-40 20,20 14,70" />
      </g>
      {/* 颈 */}
      <path d="M-8,-146 L-9,-126 M8,-146 L9,-126" fill="none" stroke={INK} strokeWidth={1.2} />
      {/* 头 */}
      <ellipse cy={-170} rx={19} ry={25} fill="#fff" stroke={INK} strokeWidth={1.2} />
      <path d="M-20,-174 C-24,-202 24,-204 20,-174 C12,-190 -10,-190 -20,-174 Z" fill="#fff" stroke={INK} strokeWidth={1.1} />
      <g fill="none" stroke={INK} strokeWidth={0.9} strokeLinecap="round">
        <path d="M-8,-196 C-14,-188 -16,-182 -17,-174 M0,-198 C-4,-190 -6,-184 -6,-178 M8,-196 C12,-188 14,-182 16,-176" />
        <path d="M-11,-168 q4,3 8,0 M3,-168 q4,3 8,0" />
        <path d="M0,-166 l-2,10 h3.5" />
        <path d="M-5,-150 q5,3 10,0" />
      </g>
      {/* 基座 */}
      <rect x={-124} y={70} width={248} height={12} fill={INK} />
      <line x1={-124} y1={88} x2={124} y2={88} stroke={INK} strokeWidth={0.8} strokeDasharray="4 4" />
    </g>
  )
}

/** 伸出的手（线稿）：前臂、掌、四指与拇指，指尖托住一个六边形节点。 */
function Hand({ fill, turn }: { fill: number; turn: number }) {
  const fingers: Array<[number, number, number]> = [
    [-15, -22, -44],
    [-5, -8, -54],
    [5, 8, -54],
    [15, 22, -44],
  ]
  const stroke = (x1: number, y1: number, x2: number, y2: number, w: number, key: string) => (
    <g key={key} strokeLinecap="round">
      <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={INK} strokeWidth={w + 2} />
      <line x1={x1} y1={y1} x2={x2} y2={y2} stroke="#fff" strokeWidth={w} />
    </g>
  )
  return (
    <g data-testid="fig-hand">
      <rect x={-22} y={42} width={44} height={140} fill="#fff" stroke={INK} strokeWidth={1.2} />
      <rect x={-26} y={96} width={52} height={10} fill={INK} />
      <path d="M-22,60 C-22,10 -24,-4 -20,-12 L20,-12 C24,-4 22,10 22,60 Z" fill="#fff" stroke={INK} strokeWidth={1.2} />
      {stroke(-22, 6, -40, -18, 11, 'thumb')}
      {fingers.map(([x, tx, ty], i) => stroke(x, -8, tx, ty, 10, `f${i}`))}
      <path d="M-12,18 q12,8 24,0 M-10,30 q10,6 20,0" fill="none" stroke={INK} strokeOpacity={0.5} strokeWidth={0.8} />
      {/* 悬浮的节点 */}
      <g transform="translate(0 -104)">
        <g className="mo-fig-move" style={{ transform: `rotate(${turn}deg)` }}>
          <polygon points={hexPoints(26)} fill="#fff" stroke={COBALT} strokeWidth={1.6} />
          <polygon
            className="mo-fig-move"
            points={hexPoints(26)}
            fill={COBALT}
            style={{ fillOpacity: fill }}
            stroke="none"
          />
          <polygon points={hexPoints(15)} fill="none" stroke={COBALT} strokeWidth={1} />
        </g>
        <g stroke={COBALT} strokeWidth={1} strokeDasharray="2 4">
          <line x1={-22} y1={30} x2={-22} y2={58} />
          <line x1={0} y1={34} x2={0} y2={56} />
          <line x1={22} y1={30} x2={22} y2={58} />
        </g>
      </g>
    </g>
  )
}

interface WelcomeFigureProps {
  activeChapter: WelcomeChapterIndex
}

/** 天使像 + 羽翼 + 手：随章节切换姿态（CSS transition，减少动态时无过渡）。 */
export const WelcomeFigure = memo(function WelcomeFigure({ activeChapter }: WelcomeFigureProps) {
  const pose = CHAPTER_POSES[activeChapter]
  const { x, y } = FIGURE_ORIGIN
  return (
    <g data-testid="welcome-figure" data-chapter={activeChapter}>
      <g transform={`translate(${x} ${y})`}>
        <Wing side={-1} droop={pose.wingDroop} scale={pose.wingScale} />
        <Wing side={1} droop={pose.wingDroop} scale={pose.wingScale} />
        <AngelBust haloScale={pose.haloScale} haloOpacity={pose.haloOpacity} />
      </g>
      <g
        className="mo-fig-move mo-fig-hand"
        style={{ transform: `translate(${pose.hand.x}px, ${pose.hand.y}px) rotate(${pose.hand.tilt}deg)` }}
      >
        <Hand fill={pose.nodeFill} turn={pose.nodeTurn} />
      </g>
    </g>
  )
})
