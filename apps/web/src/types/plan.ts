import type {
  PlanStepStatus,
  PlanStepTool,
  RiskLevel,
} from './enums'
import type { RepoCandidate } from './repoDiscovery'
import type { ResearchMode } from './task'

export const DEFAULT_RUBRIC_WEIGHTS: Record<string, number> = {
  reproducibility: 0.3,
  documentation: 0.2,
  research_value: 0.2,
  engineering_fit: 0.2,
  extensibility: 0.1,
}

export interface ClarifyingQuestion {
  id: string
  question: string
  options: string[]
  answer: string | null
  required: boolean
  /** Soft clarification: used when the user picks 不知道 */
  recommended_answer?: string | null
  why?: string | null
  affects?: string[]
  answer_source?: 'user' | 'default' | null
}

export interface PlanStep {
  id: string
  node_id: string  // F-002: matches WorkflowNode in execute graph
  title: string
  description: string
  tool: PlanStepTool
  risk_level: RiskLevel
  requires_approval: boolean
  expected_outputs: string[]
  depends_on: string[]
  user_editable: boolean
  status: PlanStepStatus
}

export interface ReportRubric {
  weights: Record<string, number>
}

export interface Plan {
  id: string
  task_id: string
  task_summary: string
  confirmed_context: string[]
  unknowns: string[]
  clarifying_questions: ClarifyingQuestion[]
  proposed_steps: PlanStep[]
  report_rubric: ReportRubric
  risk_summary: string[]
  approval_required: boolean
  repo_candidates: RepoCandidate[]
  research_mode?: ResearchMode
  research_directives?: Record<string, unknown>
  assumptions?: string[]
  created_at: string
}

export interface ClarificationAnswer {
  question_id: string
  answer: string
  source?: 'user' | 'default'
}

export interface ClarificationsRequest {
  answers: ClarificationAnswer[]
}

export interface ApprovePlanRequest {
  expected_plan_id?: string
  rubric_weights?: Record<string, number> | null
  disabled_step_ids?: string[]
}

export interface ApprovePlanResponse {
  plan: Plan
  status: string
}

/** GET/POST /api/tasks/{id}/plan-generation: is the plan being generated? */
export type PlanGenerationState = 'ready' | 'running' | 'failed' | 'idle'

export interface PlanGenerationStatus {
  task_id: string
  task_status: string
  state: PlanGenerationState
  has_plan: boolean
  plan_version?: number | null
  origin?: string | null
  started_at?: string | null
  finished_at?: string | null
  elapsed_seconds?: number | null
  error?: string | null
  /** POST only: whether this call started a run */
  started?: boolean | null
}

export interface ReplanRequest {
  reason?: string | null
}

export function rubricWeightsSum(weights: Record<string, number>): number {
  return Object.values(weights).reduce((a, b) => a + b, 0)
}

export function isRubricValid(weights: Record<string, number>): boolean {
  // Weights are relative importance; the server normalizes any positive total.
  return Object.values(weights).every((v) => v >= 0) && rubricWeightsSum(weights) > 0
}
