import { Link } from 'react-router-dom'

import { cn } from '@/lib/utils'

import type { TaskStageView } from '../taskStageState'

interface TaskStageRailProps {
  stages: TaskStageView[]
  className?: string
}

const stageClassName =
  'flex min-h-11 min-w-32 items-center gap-2 rounded-md border px-3 py-2 text-sm lg:min-w-0'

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
                className={cn(
                  stageClassName,
                  'border-[var(--mo-line)] text-slate-700 transition-colors hover:border-blue-300 hover:bg-blue-50',
                  stage.active && 'border-blue-500 bg-blue-50 font-semibold text-blue-900',
                  stage.blocked && 'border-amber-500 bg-amber-50 text-amber-900',
                )}
              >
                <span aria-hidden className="text-xs tabular-nums text-slate-500">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <span>{stage.label}</span>
                {stage.blocked && (
                  <span className="ml-auto text-xs font-normal">等待确认</span>
                )}
              </Link>
            ) : (
              <span
                aria-disabled="true"
                className={cn(
                  stageClassName,
                  'cursor-not-allowed border-slate-200 bg-slate-50 text-slate-400',
                  stage.active && 'border-slate-300 font-semibold',
                )}
              >
                <span aria-hidden className="text-xs tabular-nums">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <span>{stage.label}</span>
                <span className="sr-only">暂不可用</span>
              </span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  )
}
