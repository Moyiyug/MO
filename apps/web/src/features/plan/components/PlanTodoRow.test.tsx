import { fireEvent, render } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { PlanTodo } from '../planTodos'
import { PlanTodoRow } from './PlanTodoRow'

const todo: PlanTodo = {
  id: 'repositories',
  title: '确认调研仓库',
  summary: '已选 2 个，点击确认',
  state: 'todo',
  required: true,
}

describe('PlanTodoRow', () => {
  it('hides the body until the row is open', () => {
    const { rerender } = render(
      <PlanTodoRow todo={todo} open={false} onToggle={() => undefined}>
        仓库选择
      </PlanTodoRow>,
    )
    const body = document.getElementById('todo-repositories')
    expect(body).toHaveAttribute('hidden')
    expect(body).toHaveTextContent('仓库选择')

    rerender(
      <PlanTodoRow todo={todo} open onToggle={() => undefined}>
        仓库选择
      </PlanTodoRow>,
    )
    expect(document.getElementById('todo-repositories')).not.toHaveAttribute('hidden')
  })

  it('calls onToggle from the header button', () => {
    const onToggle = vi.fn()
    const { getByRole } = render(
      <PlanTodoRow todo={todo} open={false} onToggle={onToggle}>
        仓库选择
      </PlanTodoRow>,
    )
    fireEvent.click(getByRole('button', { name: /确认调研仓库/ }))
    expect(onToggle).toHaveBeenCalledOnce()
  })

  it('reflects open on aria-expanded', () => {
    const { getByRole, rerender } = render(
      <PlanTodoRow todo={todo} open={false} onToggle={() => undefined}>
        仓库选择
      </PlanTodoRow>,
    )
    expect(getByRole('button')).toHaveAttribute('aria-expanded', 'false')
    rerender(
      <PlanTodoRow todo={todo} open onToggle={() => undefined}>
        仓库选择
      </PlanTodoRow>,
    )
    expect(getByRole('button')).toHaveAttribute('aria-expanded', 'true')
  })

  it('sets data-state from the todo', () => {
    const { container, rerender } = render(
      <PlanTodoRow todo={todo} open={false} onToggle={() => undefined}>
        仓库选择
      </PlanTodoRow>,
    )
    expect(container.querySelector('.mo-plan-todo')).toHaveAttribute('data-state', 'todo')
    rerender(
      <PlanTodoRow todo={{ ...todo, state: 'done' }} open={false} onToggle={() => undefined}>
        仓库选择
      </PlanTodoRow>,
    )
    expect(container.querySelector('.mo-plan-todo')).toHaveAttribute('data-state', 'done')
  })
})
