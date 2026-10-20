import { Check, ChevronDown } from 'lucide-react'
import type { ReactNode } from 'react'

import type { PlanTodo } from '../planTodos'

interface PlanTodoRowProps {
  todo: PlanTodo
  open: boolean
  onToggle: () => void
  /** 1-based position, shown in the state dot for unfinished items */
  index?: number
  children: ReactNode
}

export function PlanTodoRow({ todo, open, onToggle, index, children }: PlanTodoRowProps) {
  return (
    <section className="mo-plan-todo m3-plan-todo" data-state={todo.state} data-open={open || undefined}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={`todo-${todo.id}`}
        onClick={onToggle}
      >
        <span className="m3-plan-dot" data-state={todo.state} aria-hidden>
          {todo.state === 'done' ? <Check strokeWidth={3} /> : (index ?? '')}
        </span>
        <span className="min-w-0 flex-1">
          <span className="m3-plan-todo-title">{todo.title}</span>
          <span className="m3-plan-todo-sub">{todo.summary}</span>
        </span>
        <ChevronDown className="m3-plan-chev" aria-hidden />
      </button>
      <div id={`todo-${todo.id}`} hidden={!open} className="mo-plan-todo-body m3-plan-todo-body">
        {children}
      </div>
    </section>
  )
}
