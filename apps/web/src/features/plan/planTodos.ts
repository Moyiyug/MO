export type PlanTodoId = 'clarifications' | 'repositories' | 'weights'
export type PlanTodoState = 'todo' | 'done' | 'optional'

export interface PlanTodo {
  id: PlanTodoId
  title: string
  summary: string
  state: PlanTodoState
  required: boolean
}

export interface PlanTodoInput {
  questionCount: number
  missingRequiredClarifications: number
  persistedRepoCount: number
  locallySelectedRepoCount: number
  candidateCount: number
  rubricValid: boolean
  researchMode?: 'repo' | 'paper_only'
}

function clarificationTodo(input: PlanTodoInput): PlanTodo {
  if (input.questionCount === 0) {
    return {
      id: 'clarifications',
      title: '回答澄清问题',
      summary: '没有需要回答的问题',
      state: 'done',
      required: true,
    }
  }
  if (input.missingRequiredClarifications > 0) {
    return {
      id: 'clarifications',
      title: '回答澄清问题',
      summary: `还有 ${input.missingRequiredClarifications} 个必答问题`,
      state: 'todo',
      required: true,
    }
  }
  return {
    id: 'clarifications',
    title: '回答澄清问题',
    summary: '已回答',
    state: 'done',
    required: true,
  }
}

function repositoryTodo(input: PlanTodoInput): PlanTodo {
  if (input.persistedRepoCount > 0) {
    return {
      id: 'repositories',
      title: '确认调研仓库',
      summary: `已确认 ${input.persistedRepoCount} 个仓库`,
      state: 'done',
      required: true,
    }
  }
  const summary =
    input.locallySelectedRepoCount > 0
      ? `已选 ${input.locallySelectedRepoCount} 个，点击确认`
      : input.candidateCount > 0
        ? `从 ${input.candidateCount} 个候选里选 1–5 个`
        : '没有候选仓库，请回到上一步粘贴链接'
  return {
    id: 'repositories',
    title: '确认调研仓库',
    summary,
    state: 'todo',
    required: true,
  }
}

function weightTodo(input: PlanTodoInput): PlanTodo {
  if (input.rubricValid) {
    return {
      id: 'weights',
      title: '评分权重',
      summary: '使用默认权重，可在高级设置里调整',
      state: 'optional',
      required: false,
    }
  }
  return {
    id: 'weights',
    title: '评分权重',
    summary: '权重需为非负数且至少一项大于 0（会自动归一化）',
    state: 'todo',
    required: false,
  }
}

export function buildPlanTodos(input: PlanTodoInput): PlanTodo[] {
  if (input.researchMode === 'paper_only') {
    return [clarificationTodo(input), weightTodo(input)]
  }
  return [clarificationTodo(input), repositoryTodo(input), weightTodo(input)]
}
