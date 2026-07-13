import { Link } from 'react-router-dom'

import { cn } from '@/lib/utils'

import type { TaskStageView } from '../taskStageState'

interface TaskStageRailProps {
  stages: TaskStageView[]
  className?: string
}

const stageClassName =
  'flex min-h-11 min-w-32 items-center gap-2 rounded-md border px-3 py-2 text-sm lg:min-w-0'

const progressLabel = {
  completed: '已完成',
  current: '当前阶段',
  upcoming: '后续阶段',
  unavailable: '暂不可用',
} as const

export function TaskStageRail({ stages, className }: TaskStageRailProps) {
  return (
    <nav
      className={cn('max-w-full overflow-x-auto lg:overflow-visible', className)}
      aria-label="任务阶段"
    >
      <ol className="flex min-w-max gap-2 lg:min-w-0 lg:flex-col">
        {stages.map((stage, index) => (
          <li key={stage.id} className="min-w-0">
            {stage.available ? (
              <Link
                to={stage.href}
                aria-current={stage.active ? 'step' : undefined}
                aria-label={`${stage.label}，${progressLabel[stage.progress]}${stage.blocked ? '，等待确认' : ''}`}
                data-stage-progress={stage.progress}
                className={cn(
                  stageClassName,
                  'border-[var(--mo-line)] text-slate-700 transition-colors hover:border-blue-300 hover:bg-blue-50',
                  stage.progress === 'completed' &&
                    'border-emerald-300 bg-emerald-50/70 text-emerald-900',
                  stage.progress === 'current' &&
                    'border-blue-500 bg-blue-50 font-semibold text-blue-900',
                  stage.blocked && 'border-amber-500 bg-amber-50 text-amber-900',
                )}
              >
                <span aria-hidden className="text-xs tabular-nums text-slate-500">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <span>{stage.label}</span>
                <span className="ml-auto text-xs font-normal" aria-hidden>
                  {stage.blocked ? '等待确认' : progressLabel[stage.progress]}
                </span>
              </Link>
            ) : (
              <span
                aria-disabled="true"
                aria-label={`${stage.label}，${progressLabel[stage.progress]}`}
                data-stage-progress={stage.progress}
                className={cn(
                  stageClassName,
                  'cursor-not-allowed border-slate-200 bg-slate-50 text-slate-400',
                  stage.progress === 'current' && 'border-slate-300 font-semibold',
                )}
              >
                <span aria-hidden className="text-xs tabular-nums">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <span>{stage.label}</span>
                <span className="ml-auto text-xs font-normal" aria-hidden>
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
