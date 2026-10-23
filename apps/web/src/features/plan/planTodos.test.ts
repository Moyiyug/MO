import { describe, expect, it } from 'vitest'

import { buildPlanTodos, type PlanTodoInput } from './planTodos'

const base: PlanTodoInput = {
  questionCount: 1,
  missingRequiredClarifications: 0,
  persistedRepoCount: 0,
  locallySelectedRepoCount: 0,
  candidateCount: 0,
  rubricValid: true,
}

describe('buildPlanTodos', () => {
  it('marks clarifications done when there are no questions', () => {
    const [clarifications] = buildPlanTodos({ ...base, questionCount: 0, missingRequiredClarifications: 0 })
    expect(clarifications).toMatchObject({
      id: 'clarifications',
      state: 'done',
      summary: '没有需要回答的问题',
      required: true,
    })
  })

  it('marks clarifications todo when required answers are missing', () => {
    const [clarifications] = buildPlanTodos({ ...base, questionCount: 3, missingRequiredClarifications: 2 })
    expect(clarifications.state).toBe('todo')
    expect(clarifications.summary).toContain('2')
    expect(clarifications.summary).toBe('还有 2 个必答问题')
  })

  it('marks repositories done after one repo is persisted', () => {
    const todos = buildPlanTodos({ ...base, persistedRepoCount: 1, locallySelectedRepoCount: 1 })
    expect(todos[1]).toMatchObject({
      id: 'repositories',
      state: 'done',
      summary: '已确认 1 个仓库',
      required: true,
    })
  })

  it('asks to confirm a local selection that is not persisted', () => {
    const todos = buildPlanTodos({ ...base, persistedRepoCount: 0, locallySelectedRepoCount: 2, candidateCount: 4 })
    expect(todos[1].state).toBe('todo')
    expect(todos[1].summary).toContain('已选 2 个')
  })

  it('marks weights todo when the rubric does not sum to 1', () => {
    const todos = buildPlanTodos({ ...base, rubricValid: false })
    expect(todos[2]).toMatchObject({
      id: 'weights',
      state: 'todo',
      summary: '权重需为非负数且至少一项大于 0（会自动归一化）',
      required: false,
    })
  })

  it('always returns the three todos in a fixed order', () => {
    const todos = buildPlanTodos({
      questionCount: 2,
      missingRequiredClarifications: 1,
      persistedRepoCount: 0,
      locallySelectedRepoCount: 1,
      candidateCount: 3,
      rubricValid: false,
    })
    expect(todos.map((todo) => todo.id)).toEqual(['clarifications', 'repositories', 'weights'])
    expect(todos).toHaveLength(3)
  })
})
