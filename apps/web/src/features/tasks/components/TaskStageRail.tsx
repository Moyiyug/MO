import { Check, ClipboardList, Activity, FileText, Scale } from 'lucide-react'
import { useEffect, useRef } from 'react'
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
  const activeStageRef = useRef<HTMLElement | null>(null)
  const activeStageId = stages.find((stage) => stage.active)?.id

  useEffect(() => {
    activeStageRef.current?.scrollIntoView({
      block: 'nearest',
      inline: 'center',
    })
  }, [activeStageId])

  const captureActiveStage = (element: HTMLElement | null) => {
    activeStageRef.current = element
  }

  return (
    <nav
      className={cn('mo-task-stage-rail m3-tabs m3-task-tabs', className)}
      aria-label="任务阶段"
    >
      <ol className="mo-task-stage-list">
        {stages.map((stage) => (
          <li key={stage.id} className="mo-task-stage-item" data-stage-progress={stage.progress}>
            {stage.available ? (
              <Link
                ref={stage.active ? captureActiveStage : undefined}
                to={stage.href}
                aria-current={stage.active ? 'step' : undefined}
                aria-label={`${stage.label}，${progressLabel[stage.progress]}${stage.blocked ? '，等待确认' : ''}`}
                data-stage-progress={stage.progress}
                data-stage-blocked={stage.blocked || undefined}
                className={stageClassName}
              >
                <StageGlyph stage={stage} />
                <span className="mo-task-stage-label">{stage.label}</span>
                {stage.blocked ? <span className="mo-task-stage-status" aria-hidden>等待确认</span> : null}
              </Link>
            ) : (
              <span
                ref={stage.active ? captureActiveStage : undefined}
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
