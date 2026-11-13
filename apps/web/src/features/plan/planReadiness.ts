import { PAGE_GUIDE_COPY } from '@/lib/uiCopy'
import type { TaskStatus } from '@/types'
import type { TaskBlocking } from '@/types/task'

export type PlanPrimaryAction =
  | 'confirm_repositories'
  | 'answer_clarifications'
  | 'fix_rubric'
  | 'approve_plan'
  | 'open_workflow'
  | null

export interface PlanReadinessInput {
  status: TaskStatus
  persistedRepoCount: number
  locallySelectedRepoCount: number
  missingRequiredClarifications: number
  rubricValid: boolean
  repositorySelectionChanged?: boolean
  blockingKind?: TaskBlocking['kind'] | null
  /** paper_only tasks have papers, not repositories, as the research object */
  researchMode?: 'repo' | 'paper_only'
}

export interface PlanReadinessResult {
  blocker: string | null
  primaryAction: PlanPrimaryAction
}

export function derivePlanReadiness({
  status,
  persistedRepoCount,
  locallySelectedRepoCount,
  missingRequiredClarifications,
  rubricValid,
  repositorySelectionChanged = false,
  blockingKind,
  researchMode = 'repo',
}: PlanReadinessInput): PlanReadinessResult {
  if (blockingKind === 'report_recovery') {
    return {
      blocker: '报告生成已暂停。请回到工作流，在恢复面板里决定是否重试。',
      primaryAction: 'open_workflow',
    }
  }
  if (['PLAN_APPROVED', 'EXECUTING', 'REPORT_DRAFT', 'REVIEW_REQUIRED', 'DONE'].includes(status)) {
    return { blocker: null, primaryAction: 'open_workflow' }
  }
  if (status === 'WAITING_USER_CLARIFICATION' || missingRequiredClarifications > 0) {
    return {
      blocker: missingRequiredClarifications > 0 ? '请回答所有必填澄清问题。' : null,
      primaryAction: 'answer_clarifications',
    }
  }
  if (researchMode !== 'paper_only' && (persistedRepoCount === 0 || repositorySelectionChanged)) {
    return {
      blocker:
        locallySelectedRepoCount > 0
          ? '请先确认至少一个调研仓库并写回任务。'
          : PAGE_GUIDE_COPY.planReview.blockReasons.noRepoSelected,
      primaryAction: 'confirm_repositories',
    }
  }
  if (!rubricValid) {
    return {
      blocker: '评分权重需为非负数且至少一项大于 0。',
      primaryAction: 'fix_rubric',
    }
  }
  if (status === 'WAITING_USER_APPROVAL') {
    return { blocker: null, primaryAction: 'approve_plan' }
  }
  return { blocker: null, primaryAction: null }
}
