import { CheckCircle2 } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'

import { cn } from '@/lib/utils'

import type { TaskStageView } from '../taskStageState'

interface TaskStageRailProps {
  stages: TaskStageView[]
  className?: string
}

const stageClassName =
  'mo-task-stage-link flex min-h-11 min-w-32 items-center gap-2 px-3 py-2 lg:min-w-0'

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
      className={cn('mo-task-stage-rail max-w-full overflow-x-auto lg:overflow-visible', className)}
      aria-label="任务阶段"
    >
      <ol className="mo-task-stage-list flex min-w-max gap-2 lg:min-w-0 lg:flex-col">
        {stages.map((stage, index) => (
          <li key={stage.id} className="mo-task-stage-item min-w-0">
            {stage.available ? (
              <Link
                ref={stage.active ? captureActiveStage : undefined}
                to={stage.href}
                aria-current={stage.active ? 'step' : undefined}
                aria-label={`${stage.label}，${progressLabel[stage.progress]}${stage.blocked ? '，等待确认' : ''}`}
                data-stage-progress={stage.progress}
                data-stage-blocked={stage.blocked || undefined}
                className={cn(
                  stageClassName,
                  'transition-colors',
                  stage.progress === 'current' && 'font-semibold',
                )}
              >
                <span aria-hidden className="mo-task-stage-coordinate text-xs tabular-nums">
                  {stage.progress === 'completed' ? <CheckCircle2 aria-hidden className="h-4 w-4 text-emerald-600" /> : String(index + 1).padStart(2, '0')}
                </span>
                <span className="mo-task-stage-label">{stage.label}</span>
                <span className="mo-task-stage-status ml-auto font-normal" aria-hidden>
                  {stage.blocked ? '等待确认' : progressLabel[stage.progress]}
                </span>
              </Link>
            ) : (
              <span
                ref={stage.active ? captureActiveStage : undefined}
                aria-disabled="true"
                aria-current={stage.active ? 'step' : undefined}
                aria-label={`${stage.label}，${progressLabel[stage.progress]}`}
                data-stage-progress={stage.progress}
                className={cn(
                  stageClassName,
                  'cursor-not-allowed',
                  stage.progress === 'current' && 'font-semibold',
                )}
              >
                <span aria-hidden className="mo-task-stage-coordinate text-xs tabular-nums">
                  {stage.progress === 'completed' ? <CheckCircle2 aria-hidden className="h-4 w-4 text-emerald-600" /> : String(index + 1).padStart(2, '0')}
                </span>
                <span className="mo-task-stage-label">{stage.label}</span>
                <span className="mo-task-stage-status ml-auto font-normal" aria-hidden>
                  {progressLabel[stage.progress]}
                </span>
              </span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  )
}
