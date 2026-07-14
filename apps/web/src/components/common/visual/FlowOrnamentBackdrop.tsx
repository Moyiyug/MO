import { OrnamentLayer } from './OrnamentLayer'

interface FlowOrnamentBackdropProps {
  total: number
  completed: number
  running: number
  waitingUser: number
}

export function FlowOrnamentBackdrop({ total, completed, running, waitingUser }: FlowOrnamentBackdropProps) {
  const progress = total > 0 ? completed / total : 0

  return (
    <div className="pointer-events-none absolute inset-0 z-0 h-full w-full" aria-hidden="true">
      {/* 左上 — hand 引导手势 */}
      <OrnamentLayer
        variant="hand"
        size="lg"
        tone="blue"
        motion={running > 0 ? 'float' : 'none'}
        placement="center"
        density="low"
        className="absolute left-[3%] top-[6%] opacity-18"
      />
      {/* 右上 — halo / bird 状态提示 */}
      <OrnamentLayer
        variant={waitingUser > 0 ? 'halo' : 'bird'}
        size="md"
        tone={waitingUser > 0 ? 'amber' : 'slate'}
        motion={waitingUser > 0 ? 'pulse' : 'none'}
        placement="center"
        density="low"
        className="absolute right-[3%] top-[8%] opacity-16"
      />
      {/* 左下 — wing 羽翼支撑 */}
      <OrnamentLayer
        variant="wing"
        size="lg"
        tone="slate"
        motion="float"
        placement="center"
        density="low"
        className="absolute left-[6%] bottom-[8%] opacity-14"
      />
      {/* 右下 — completion-bloom / bird 完成反馈 */}
      <OrnamentLayer
        variant={progress >= 0.8 ? 'completion-bloom' : 'bird'}
        size="lg"
        tone={progress >= 0.8 ? 'green' : 'blue'}
        motion={progress > 0 ? 'settle' : 'none'}
        placement="center"
        density="low"
        className="absolute right-[6%] bottom-[6%] opacity-18"
      />
    </div>
  )
}
