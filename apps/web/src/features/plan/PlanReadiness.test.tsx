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
