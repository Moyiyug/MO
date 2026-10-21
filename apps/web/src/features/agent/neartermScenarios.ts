/** Near-term Agent scenarios (evidence Q&A, critique, supplement, NL create). */

export type NeartermSkillId =
  | 'evidence-qa'
  | 'report-critic'
  | 'literature-scout'
  | 'task-workflow'

export interface NeartermScenario {
  id: NeartermSkillId
  code: string
  label: string
  summary: string
  /** Draft prompt filled into the composer. `{task}` replaced when a task is bound. */
  promptTemplate: string
  /** Report-bound scenarios require selecting a task with a report. */
  requiresTask: boolean
}

export const NEARTERMS_SCENARIOS: readonly NeartermScenario[] = [
  {
    id: 'evidence-qa',
    code: '01 / QA',
    label: '报告问答',
    summary: '围绕报告提问，回答只引用证据账本；无证据标「推断」。',
    promptTemplate:
      '请基于任务{task}的报告与证据账本回答：为什么报告会给出当前结论？请用 [E01] 形式引用证据；没有证据的部分请明确标成「推断」。',
    requiresTask: true,
  },
  {
    id: 'report-critic',
    code: '02 / REVIEW',
    label: '报告审阅',
    summary: '挑证据不足、对比缺跑分、引用对不上的句子，并建议改写。',
    promptTemplate:
      '请审阅任务{task}的当前报告：先只阅读报告与质量闸门，列出证据不足、对比表缺跑分、引用与原文对不上的问题。对每条问题引用原句、写出 canonical section_key（如 method_comparison）与改写建议。本轮不要调用再生/改写工具；等我确认某一句后再改。',
    requiresTask: true,
  },
  {
    id: 'literature-scout',
    code: '03 / FILL',
    label: '补证据',
    summary: '针对缺口跑一轮论文搜索，写入证据账本后再更新相关章节。',
    promptTemplate:
      '任务{task}的报告里有证据缺口。请先读取证据与质量闸门，说明缺口，再提议调用论文搜索补一轮；我确认后写入证据账本并更新相关章节。',
    requiresTask: true,
  },
  {
    id: 'task-workflow',
    code: '04 / NEW',
    label: '自然语言建任务',
    summary: '一句话整理成仓库 / 问题边界 / 对比对象，审批后再创建。',
    promptTemplate:
      '请把下面这句话整理成研究任务参数（goal、repo_urls、问题边界、对比对象）。整理完先给我确认，再调用创建任务（需审批）：\n',
    requiresTask: false,
  },
] as const

export function promptForScenario(
  scenario: NeartermScenario,
  taskId: string | null,
  taskTitle?: string | null,
): string {
  if (scenario.requiresTask) {
    // Never put a raw task id into the user's words; use the task's name.
    const title = taskTitle?.trim()
    const token = taskId?.trim() ? (title ? `「${title}」` : '（已绑定的任务）') : '（请先在下方选择任务）'
    return scenario.promptTemplate.replaceAll('{task}', token)
  }
  return scenario.promptTemplate
}
