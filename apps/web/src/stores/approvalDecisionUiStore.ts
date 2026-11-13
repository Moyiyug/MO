import { create } from 'zustand'

type DecisionIssue = { text: string; retired: boolean; sessionId: string | undefined }

export const useApprovalDecisionUi = create(() => ({
  issues: new Map<string, DecisionIssue>(),
  checking: false,
  submitting: false,
}))
