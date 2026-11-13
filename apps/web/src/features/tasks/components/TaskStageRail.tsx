import { Check, ClipboardList, Activity, FileText, Scale } from 'lucide-react'
import { Link } from 'react-router-dom'

import { cn } from '@/lib/utils'

import type { TaskStageView } from '../taskStageState'

interface TaskStageRailProps {
  stages: TaskStageView[]
  className?: string
}

const stageClassName = 'mo-task-stage-link m3-tab'

const STAGE_ICON = {
  plan: ClipboardList,
  workflow: Activity,
  report: FileText,
  basis: Scale,
} as const

const progressLabel = {
  completed: '已完成',
  current: '当前阶段',
  upcoming: '后续阶段',
  unavailable: '暂不可用',
} as const

export function TaskStageRail({ stages, className }: TaskStageRailProps) {
  const activeIndex = stages.findIndex((stage) => stage.active)

  return (
    <nav
      className={cn('mo-task-stage-rail m3-tabs m3-task-tabs', className)}
      aria-label="任务阶段"
    >
      <ol className="mo-task-stage-list" style={{ '--m3-task-stage-index': activeIndex } as React.CSSProperties}>
        {stages.map((stage) => (
          <li key={stage.id} className="mo-task-stage-item" data-stage-progress={stage.progress}>
            {stage.available ? (
              <Link
                to={stage.href}
                aria-current={stage.active ? 'step' : undefined}
                aria-label={`${stage.label}，${progressLabel[stage.progress]}${stage.blocked ? '，等待确认' : ''}`}
                data-stage-progress={stage.progress}
                data-stage-blocked={stage.blocked || undefined}
                className={stageClassName}
              >
                <StageGlyph stage={stage} />
                <span className="mo-task-stage-label">{stage.label}</span>
              </Link>
            ) : (
              <span
                aria-disabled="true"
                aria-current={stage.active ? 'step' : undefined}
                aria-label={`${stage.label}，${progressLabel[stage.progress]}`}
                data-stage-progress={stage.progress}
                className={stageClassName}
              >
                <StageGlyph stage={stage} />
                <span className="mo-task-stage-label">{stage.label}</span>

              </span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  )
}

function StageGlyph({ stage }: { stage: TaskStageView }) {
  if (stage.progress === 'completed') {
    return (
      <span aria-hidden className="mo-task-stage-coordinate m3-tab-done">
        <Check aria-hidden strokeWidth={3.2} />
      </span>
    )
  }
  const Icon = STAGE_ICON[stage.id]
  return <Icon aria-hidden className="mo-task-stage-coordinate" />
}
