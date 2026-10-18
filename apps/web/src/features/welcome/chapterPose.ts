import type { WelcomeChapterIndex } from './useWelcomeProgress'

/** 每个章节对应的构图状态：翅膀、手、光环、扇形、同心圆、读数、迷你流程图进度。 */
export interface ChapterPose {
  /** 翅膀下垂角（度，0 = 完全展开，越大越收拢） */
  wingDroop: number
  wingScale: number
  haloScale: number
  haloOpacity: number
  /** 手掌位置（SVG 坐标）与倾角 */
  hand: { x: number; y: number; tilt: number }
  /** 手托六边形的填充度 0–1 与旋转角 */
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
    wingDroop: 40, wingScale: 0.82, haloScale: 0.8, haloOpacity: 0.55,
    hand: { x: 1100, y: 800, tilt: -6 }, nodeFill: 0, nodeTurn: 0,
    sectorRotate: -14, sectorScale: 0.8, ringScale: 0.85,
    flowDone: 1, flowLabel: '待开始', readout: 'CH 01 · SCOPE · θ 046.0°',
  },
  1: {
    wingDroop: 24, wingScale: 0.92, haloScale: 0.96, haloOpacity: 0.75,
    hand: { x: 1112, y: 770, tilt: 3 }, nodeFill: 0.34, nodeTurn: 20,
    sectorRotate: -4, sectorScale: 0.92, ringScale: 1,
    flowDone: 3, flowLabel: '进行中', readout: 'CH 02 · TRACE · θ 058.5°',
  },
  2: {
    wingDroop: 10, wingScale: 1, haloScale: 1.12, haloOpacity: 0.9,
    hand: { x: 1096, y: 730, tilt: -3 }, nodeFill: 0.7, nodeTurn: 40,
    sectorRotate: 6, sectorScale: 1.06, ringScale: 1.12,
    flowDone: 4, flowLabel: '待审批', readout: 'CH 03 · GATE · θ 071.0°',
  },
  3: {
    wingDroop: -6, wingScale: 1.08, haloScale: 1.3, haloOpacity: 1,
    hand: { x: 1104, y: 690, tilt: 4 }, nodeFill: 1, nodeTurn: 60,
    sectorRotate: 16, sectorScale: 1.2, ringScale: 1.26,
    flowDone: 5, flowLabel: '已完成', readout: 'CH 04 · VERSION · θ 084.5°',
  },
}
