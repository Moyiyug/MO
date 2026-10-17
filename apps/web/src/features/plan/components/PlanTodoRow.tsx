import { CheckCircle2, ChevronDown, Circle } from 'lucide-react'
import type { ReactNode } from 'react'

import type { PlanTodo } from '../planTodos'

interface PlanTodoRowProps {
  todo: PlanTodo
  open: boolean
  onToggle: () => void
  children: ReactNode
}

const iconClass = {
  done: 'text-green-700',
  todo: 'text-amber-600',
  optional: 'text-muted-foreground',
} as const

export function PlanTodoRow({ todo, open, onToggle, children }: PlanTodoRowProps) {
  const Icon = todo.state === 'done' ? CheckCircle2 : Circle
  return (
    <section className="mo-plan-todo" data-state={todo.state}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={`todo-${todo.id}`}
        onClick={onToggle}
      >
        <Icon className={iconClass[todo.state]} aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block text-base font-medium">{todo.title}</span>
          <span className="block text-sm text-[var(--mo-ink-muted)]">{todo.summary}</span>
        </span>
        <ChevronDown className={open ? 'rotate-180 transition-transform' : 'transition-transform'} aria-hidden />
      </button>
      <div id={`todo-${todo.id}`} hidden={!open} className="mo-plan-todo-body">
        {children}
      </div>
    </section>
  )
}
