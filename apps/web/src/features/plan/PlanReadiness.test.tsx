import { describe, expect, it } from 'vitest'

import { derivePlanReadiness } from './planReadiness'

describe('derivePlanReadiness', () => {
  it('prioritizes a persisted repository selection before approval', () => {
    expect(
      derivePlanReadiness({
        status: 'WAITING_USER_APPROVAL',
        persistedRepoCount: 0,
        locallySelectedRepoCount: 2,
        missingRequiredClarifications: 0,
        rubricValid: true,
      }),
    ).toMatchObject({
      blocker: '请先确认至少一个调研仓库并写回任务。',
      primaryAction: 'confirm_repositories',
    })
  })

  it('requires unanswered clarification before approval', () => {
    expect(
      derivePlanReadiness({
        status: 'WAITING_USER_CLARIFICATION',
        persistedRepoCount: 1,
        locallySelectedRepoCount: 1,
        missingRequiredClarifications: 1,
        rubricValid: true,
      }),
    ).toMatchObject({
      blocker: '请回答所有必填澄清问题。',
      primaryAction: 'answer_clarifications',
    })
  })

  it('sends a paused report back to the workflow instead of plan approval', () => {
    expect(
      derivePlanReadiness({
        status: 'WAITING_USER_APPROVAL',
        persistedRepoCount: 1,
        locallySelectedRepoCount: 1,
        missingRequiredClarifications: 0,
        rubricValid: true,
        blockingKind: 'report_recovery',
      }),
    ).toEqual({
      blocker: '报告生成已暂停。请回到工作流，在恢复面板里决定是否重试。',
      primaryAction: 'open_workflow',
    })
  })

  it('offers approval only when the waiting plan is ready', () => {
    expect(
      derivePlanReadiness({
        status: 'WAITING_USER_APPROVAL',
        persistedRepoCount: 1,
        locallySelectedRepoCount: 1,
        missingRequiredClarifications: 0,
        rubricValid: true,
      }),
    ).toEqual({ blocker: null, primaryAction: 'approve_plan' })
  })

  it('links an approved plan to Workflow without starting execution', () => {
    expect(
      derivePlanReadiness({
        status: 'PLAN_APPROVED',
        persistedRepoCount: 1,
        locallySelectedRepoCount: 1,
        missingRequiredClarifications: 0,
        rubricValid: true,
      }),
    ).toEqual({ blocker: null, primaryAction: 'open_workflow' })
  })
})

describe('paper-only readiness (M2)', () => {
  it('does not require repositories for paper_only tasks', () => {
    expect(
      derivePlanReadiness({
        status: 'WAITING_USER_APPROVAL',
        persistedRepoCount: 0,
        locallySelectedRepoCount: 0,
        missingRequiredClarifications: 0,
        rubricValid: true,
        researchMode: 'paper_only',
      }),
    ).toEqual({ blocker: null, primaryAction: 'approve_plan' })
  })
})
