import type { NodeStatus } from '@/types/enums'

/** MO_Frontend §7.3 — amber=待用户、blue=运行中、emerald=完成、red=失败、slate=待定/跳过 */
export const NODE_STYLE: Record<NodeStatus, string> = {
  pending: 'bg-[var(--m3-st-idle-c)] text-[var(--m3-st-idle-o)]',
  running: 'bg-[var(--m3-st-run-c)] text-[var(--m3-st-run-o)] mo-node-running',
  waiting_user: 'bg-[var(--m3-st-wait-c)] text-[var(--m3-st-wait-o)] mo-node-waiting',
  completed: 'bg-[var(--m3-st-ok-c)] text-[var(--m3-st-ok-o)]',
  failed: 'bg-[var(--m3-st-bad-c)] text-[var(--m3-st-bad-o)]',
  skipped: 'bg-m3-surface-container-low text-m3-muted opacity-70',
}

/** DESIGN-B §1.4 status pills: tonal fill + dark ink, no outline. */
export const TASK_STATUS_STYLE: Record<string, string> = {
  CREATED: 'border-transparent bg-[var(--m3-st-idle-c)] text-[var(--m3-st-idle-o)]',
  PLANNING: 'border-transparent bg-[var(--m3-st-run-c)] text-[var(--m3-st-run-o)]',
  WAITING_USER_CLARIFICATION: 'border-transparent bg-[var(--m3-st-wait-c)] text-[var(--m3-st-wait-o)] mo-node-waiting',
  WAITING_USER_APPROVAL: 'border-transparent bg-[var(--m3-st-wait-c)] text-[var(--m3-st-wait-o)] mo-node-waiting',
  PLAN_APPROVED: 'border-transparent bg-[var(--m3-st-ok-c)] text-[var(--m3-st-ok-o)]',
  EXECUTING: 'border-transparent bg-[var(--m3-st-run-c)] text-[var(--m3-st-run-o)] mo-node-running',
  REPLANNING: 'border-transparent bg-[var(--m3-st-run-c)] text-[var(--m3-st-run-o)]',
  REPORT_DRAFT: 'border-transparent bg-[var(--m3-st-draft-c)] text-[var(--m3-st-draft-o)]',
  REVIEW_REQUIRED: 'border-transparent bg-[var(--m3-st-wait-c)] text-[var(--m3-st-wait-o)] mo-node-waiting',
  DONE: 'border-transparent bg-[var(--m3-st-ok-c)] text-[var(--m3-st-ok-o)]',
  FAILED: 'border-transparent bg-[var(--m3-st-bad-c)] text-[var(--m3-st-bad-o)]',
}

// NODE_STATUS_LABEL 已废弃 — 文案统一从 @/lib/uiCopy 的 NODE_STATUS_COPY 获取
