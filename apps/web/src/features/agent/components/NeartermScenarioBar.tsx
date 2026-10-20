import { BookOpenCheck, FileSearch, FlaskConical, MessageSquareQuote } from 'lucide-react'

import { useTasks } from '@/api/tasks'
import type { TaskResponse } from '@/types/task'
import { useAgentUiStore } from '@/stores/agentUiStore'

import {
  NEARTERMS_SCENARIOS,
  promptForScenario,
  type NeartermScenario,
  type NeartermSkillId,
} from '../neartermScenarios'

const ICONS: Record<NeartermSkillId, typeof MessageSquareQuote> = {
  'evidence-qa': MessageSquareQuote,
  'report-critic': BookOpenCheck,
  'literature-scout': FileSearch,
  'task-workflow': FlaskConical,
}

export interface NeartermScenarioBarProps {
  draftKey: string
}

export function NeartermScenarioBar({ draftKey }: NeartermScenarioBarProps) {
  const selectedSkillId = useAgentUiStore((state) => state.selectedSkillId)
  const boundTaskId = useAgentUiStore((state) => state.boundTaskId)
  const setSelectedSkillId = useAgentUiStore((state) => state.setSelectedSkillId)
  const setBoundTaskId = useAgentUiStore((state) => state.setBoundTaskId)
  const setDraft = useAgentUiStore((state) => state.setDraft)
  const tasksQuery = useTasks()
  const tasks: TaskResponse[] = tasksQuery.data ?? []

  const titleOf = (taskId: string | null) => tasks.find((task) => task.task_id === taskId)?.goal ?? null

  const applyScenario = (scenario: NeartermScenario) => {
    setSelectedSkillId(scenario.id)
    setDraft(draftKey, promptForScenario(scenario, boundTaskId, titleOf(boundTaskId)))
  }

  const onTaskChange = (taskId: string) => {
    const next = taskId || null
    setBoundTaskId(next)
    const scenario = NEARTERMS_SCENARIOS.find((item) => item.id === selectedSkillId)
    if (scenario?.requiresTask) {
      setDraft(draftKey, promptForScenario(scenario, next, titleOf(next)))
    }
  }

  return (
    <div className="space-y-3" aria-label="近期研究场景">
      <div className="mo-prompt-slices" aria-label="四个近期能力">
        {NEARTERMS_SCENARIOS.map((scenario, index) => {
          const Icon = ICONS[scenario.id]
          const active = selectedSkillId === scenario.id
          return (
            <button
              key={scenario.id}
              type="button"
              className={`mo-prompt-slice mo-prompt-slice--${(index % 3) + 1} group ${active ? 'ring-2 ring-[var(--mo-blue)]' : ''}`}
              aria-pressed={active}
              onClick={() => applyScenario(scenario)}
            >
              <span className="mo-prompt-code">{scenario.code}</span>
              <span className="mo-prompt-icon"><Icon aria-hidden="true" /></span>
              <span className="mo-prompt-copy">
                <strong>{scenario.label}</strong>
                <small>{scenario.summary}</small>
              </span>
            </button>
          )
        })}
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-2 px-1 text-xs text-[var(--mo-ink-muted)]">
        <label className="inline-flex min-w-0 items-center gap-2">
          <span className="shrink-0">绑定任务</span>
          <select
            aria-label="绑定研究报告任务"
            className="max-w-[min(100%,28rem)] rounded border border-[var(--mo-line)] bg-white px-2 py-1 text-sm text-[var(--mo-ink)]"
            value={boundTaskId ?? ''}
            onChange={(event) => onTaskChange(event.target.value)}
          >
            <option value="">不绑定（仅自然语言建任务可不选）</option>
            {tasks.map((task) => (
              <option key={task.task_id} value={task.task_id}>
                {task.goal.slice(0, 72)}{task.goal.length > 72 ? '…' : ''} · {task.status}
              </option>
            ))}
          </select>
        </label>
        {tasksQuery.isError ? <span role="alert">任务列表加载失败，仍可手写 task_id。</span> : null}
        {selectedSkillId && NEARTERMS_SCENARIOS.find((s) => s.id === selectedSkillId)?.requiresTask && !boundTaskId ? (
          <span role="status">报告相关场景建议先选择任务。</span>
        ) : null}
      </div>
    </div>
  )
}
