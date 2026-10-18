import type { WelcomeChapterIndex } from './useWelcomeProgress'

/** 每个章节对应的主视觉状态：羽翼、流纹山、马赛克衬底、手、扇形、同心圆、读数、迷你流程图进度。 */
export interface ChapterPose {
  /** 刀刃碎片展开度 0（收拢）→1（完全展开）；shardLift 为棱柱上浮（px） */
  shardOpen: number
  shardLift: number
  wingScale: number
  angelOpacity: number
  /** 流纹山：缩放、上移（SVG 单位）、上下镜像副本的不透明度 */
  ridgeScale: number
  ridgeShift: number
  ridgeMirror: number
  /** 黑蓝马赛克衬底：位移与两种主色（钴蓝/黑）的不透明度 */
  plate: { dx: number; dy: number; cobalt: number; ink: number }
  /** 手/枝杈：位置、倾角、不透明度（首章不出现） */
  hand: { x: number; y: number; tilt: number; opacity: number }
  /** 手中六边形的填充度与旋转（度） */
  nodeFill: number
  nodeTurn: number
  sectorRotate: number
  sectorScale: number
  ringScale: number
  /** 迷你流程图已完成节点数（共 5） */
  flowDone: number
  flowLabel: string
  readout: string
}

export const CHAPTER_POSES: Record<WelcomeChapterIndex, ChapterPose> = {
  0: {
    shardOpen: 0.15, shardLift: 0, wingScale: 0.88, angelOpacity: 1,
    ridgeScale: 1, ridgeShift: 0, ridgeMirror: 0,
    plate: { dx: 0, dy: 0, cobalt: 0.95, ink: 0.3 },
    hand: { x: 1160, y: 560, tilt: -8, opacity: 0 },
    nodeFill: 0, nodeTurn: 0,
    sectorRotate: -14, sectorScale: 0.8, ringScale: 0.85,
    flowDone: 1, flowLabel: '待开始', readout: 'CH 01 · SCOPE · θ 046.0°',
  },
  1: {
    shardOpen: 0.5, shardLift: 8, wingScale: 0.94, angelOpacity: 0.98,
    ridgeScale: 1.06, ridgeShift: -12, ridgeMirror: 0.2,
    plate: { dx: 36, dy: -22, cobalt: 0.55, ink: 0.85 },
    hand: { x: 1170, y: 500, tilt: 0, opacity: 1 },
    nodeFill: 0.34, nodeTurn: 20,
    sectorRotate: -4, sectorScale: 0.92, ringScale: 1,
    flowDone: 3, flowLabel: '进行中', readout: 'CH 02 · TRACE · θ 058.5°',
  },
  2: {
    shardOpen: 0.8, shardLift: 16, wingScale: 1, angelOpacity: 1,
    ridgeScale: 1.12, ridgeShift: -26, ridgeMirror: 0.36,
    plate: { dx: -24, dy: 30, cobalt: 0.95, ink: 0.55 },
    hand: { x: 1158, y: 468, tilt: -5, opacity: 1 },
    nodeFill: 0.7, nodeTurn: 40,
    sectorRotate: 6, sectorScale: 1.06, ringScale: 1.12,
    flowDone: 4, flowLabel: '待审批', readout: 'CH 03 · GATE · θ 071.0°',
  },
  3: {
    shardOpen: 1, shardLift: 24, wingScale: 1.06, angelOpacity: 1,
    ridgeScale: 1.18, ridgeShift: -42, ridgeMirror: 0.52,
    plate: { dx: 12, dy: -8, cobalt: 0.35, ink: 0.95 },
    hand: { x: 1166, y: 436, tilt: 4, opacity: 1 },
    nodeFill: 1, nodeTurn: 60,
    sectorRotate: 16, sectorScale: 1.2, ringScale: 1.26,
    flowDone: 5, flowLabel: '已完成', readout: 'CH 04 · VERSION · θ 084.5°',
  },
}
