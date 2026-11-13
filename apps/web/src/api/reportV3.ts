import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseQueryOptions,
} from '@tanstack/react-query'

import type {
  CanonicalReportSectionKey,
  RegenerationPlan,
  RegenerationPlanCreate,
  RegenerateSectionRequest,
  RegenerationResult,
  ReportQualityEvaluation,
  ReportEvidenceIndexResponse,
  ActionDescriptor,
  ReportGenerationProgress,
  ReportRecoveryAction,
  ReportSnapshot,
  ReportSnapshotSummary,
  SuggestedBudget,
} from '@/types'

import { artifactKeys } from './artifacts'
import { api, REGENERATION_TIMEOUT_MS } from './client'
import { reportKeys } from './report'
import { taskKeys } from './tasks'

export type { RegenerationPlan, RegenerationPlanCreate } from '@/types/reportRegeneration'

export function createRegenerationPlan(taskId: string, payload: RegenerationPlanCreate): Promise<RegenerationPlan> {
  return api(`${taskReportPath(taskId)}/regeneration-plans`, { method: 'POST', body: JSON.stringify(payload) })
}

export function approveRegenerationPlan(taskId: string, plan: RegenerationPlan, idempotencyKey: string): Promise<RegenerationPlan> {
  return api(`${taskReportPath(taskId)}/regeneration-plans/${encodeURIComponent(plan.id)}/approve`, {
    method: 'POST',
    body: JSON.stringify({ expected_fingerprint: plan.fingerprint, approved_budget: plan.proposed_budget, idempotency_key: idempotencyKey, acknowledge_possible_duplicate_charge: false }),
  })
}

function taskReportPath(taskId: string): string {
  return `/api/tasks/${encodeURIComponent(taskId)}/report`
}

export const reportV3Keys = {
  all: (taskId: string) => ['report-v3', taskId] as const,
  versions: (taskId: string) => ['report-v3', taskId, 'versions'] as const,
  version: (taskId: string, version: number) =>
    ['report-v3', taskId, 'version', version] as const,
  quality: (taskId: string) => ['report-v3', taskId, 'quality'] as const,
  progress: (taskId: string) => ['report-v3', taskId, 'progress'] as const,
  evidenceIndex: (taskId: string, version: number) =>
    ['report-v3', taskId, 'version', version, 'evidence-index'] as const,
}

export function fetchReportVersions(taskId: string): Promise<ReportSnapshotSummary[]> {
  return api<ReportSnapshotSummary[]>(`${taskReportPath(taskId)}/versions`)
}

export function fetchReportVersion(
  taskId: string,
  version: number,
): Promise<ReportSnapshot> {
  return api<ReportSnapshot>(`${taskReportPath(taskId)}/versions/${version}`)
}

export function fetchReportQuality(taskId: string): Promise<ReportQualityEvaluation> {
  return api<ReportQualityEvaluation>(`${taskReportPath(taskId)}/quality`)
}

export function fetchReportProgress(taskId: string): Promise<ReportGenerationProgress> {
  return api<ReportGenerationProgress>(`${taskReportPath(taskId)}/progress`)
}

const RECOVERY_RETRY_HIDDEN_CODES = new Set([
  'EVIDENCE_INSUFFICIENT',
  'RESEARCH_QUESTION_UNSATISFIED',
  'APPROVED_OBJECT_COVERAGE_GAP',
  'OPERATOR_REVIEW',
])

/** Evidence gaps and operator review need a new input. Approval is not execute. */
export function recoveryOffersRetry(failureCode: string | null | undefined): boolean {
  return failureCode == null || !RECOVERY_RETRY_HIDDEN_CODES.has(failureCode)
}

export function sourceStatusLines(progress: ReportGenerationProgress): string[] {
  return [progress.ingest_note, progress.literature_note, progress.comparison_note].filter(
    (line): line is string => Boolean(line),
  )
}

export function fetchReportEvidenceIndex(
  taskId: string,
  version: number,
): Promise<ReportEvidenceIndexResponse> {
  return api<ReportEvidenceIndexResponse>(
    `${taskReportPath(taskId)}/versions/${version}/evidence-index`,
  )
}

export function regenerateReportSection(
  taskId: string,
  sectionKey: CanonicalReportSectionKey,
  payload: RegenerateSectionRequest,
): Promise<RegenerationResult> {
  return api<RegenerationResult>(
    `${taskReportPath(taskId)}/sections/${encodeURIComponent(sectionKey)}/regenerate`,
    { method: 'POST', body: JSON.stringify(payload) },
    undefined,
    REGENERATION_TIMEOUT_MS,
  )
}

// Mirrors DEFAULT_RECOVERY_BUDGET in report_operation_close.py (a whole report needs ~12 calls).
export const FALLBACK_RECOVERY_BUDGET = {
  max_logical_calls: 24,
  max_transport_attempts: 48,
  max_wall_seconds: 1200,
}

function paidRecovery(action: ReportRecoveryAction): boolean {
  return action === 'approve_retry' || action === 'choose_bounded_report'
}

function needsChargeAck(
  recovery: NonNullable<ReportGenerationProgress['recovery']>,
  action: ReportRecoveryAction,
  descriptor?: ActionDescriptor,
): boolean {
  if (descriptor) return descriptor.requires.includes('charge_ack')
  return paidRecovery(action) && recovery.requires_unknown_charge_ack === true
}

/** @deprecated Prefer submitDecision. The old recovery endpoint stays for callers without a descriptor. */
export function decideReportRecovery(
  taskId: string,
  recovery: NonNullable<ReportGenerationProgress['recovery']>,
  action: ReportRecoveryAction,
  chargeAcknowledged = false,
  descriptor?: ActionDescriptor,
): Promise<{ task_status: string; requires_explicit_execute: boolean }> {
  const sendBudget = descriptor ? descriptor.requires.includes('budget') : paidRecovery(action)
  const acknowledgePossibleDuplicateCharge =
    needsChargeAck(recovery, action, descriptor) && chargeAcknowledged === true
  return api(`/api/tasks/${encodeURIComponent(taskId)}/report/recovery`, {
    method: 'POST',
    body: JSON.stringify({
      interrupt_id: recovery.interrupt_id,
      idempotency_key: `recovery-${recovery.interrupt_id}`,
      expected_plan_version: recovery.expected_plan_version,
      expected_manifest_fingerprint: recovery.expected_manifest_fingerprint,
      action,
      acknowledge_possible_duplicate_charge: acknowledgePossibleDuplicateCharge,
      ...(sendBudget
        ? { approved_budget: descriptor?.suggested_budget ?? FALLBACK_RECOVERY_BUDGET }
        : {}),
    }),
  })
}

export function submitDecision(
  taskId: string,
  descriptor: ActionDescriptor,
  input: {
    budget?: SuggestedBudget | null
    chargeAck?: boolean
    startExecution?: boolean
  } = {},
): Promise<{ execution_started: boolean }> {
  const sendBudget = descriptor.requires.includes('budget')
  return api(`/api/tasks/${encodeURIComponent(taskId)}/decisions`, {
    method: 'POST',
    body: JSON.stringify({
      decision_token: descriptor.decision_token,
      action: descriptor.action,
      charge_ack: descriptor.requires.includes('charge_ack') && input.chargeAck === true,
      start_execution: input.startExecution === true,
      ...(sendBudget
        ? { budget: input.budget ?? descriptor.suggested_budget ?? FALLBACK_RECOVERY_BUDGET }
        : {}),
    }),
  })
}

/** @deprecated Prefer submitDecision. */
export function approveReportRecovery(
  taskId: string,
  recovery: NonNullable<ReportGenerationProgress['recovery']>,
  chargeAcknowledged = false,
): Promise<{ task_status: string; requires_explicit_execute: boolean }> {
  return api(`/api/tasks/${encodeURIComponent(taskId)}/report/recovery`, {
    method: 'POST',
    body: JSON.stringify({
      interrupt_id: recovery.interrupt_id,
      idempotency_key: `recovery-${recovery.interrupt_id}`,
      expected_plan_version: recovery.expected_plan_version,
      expected_manifest_fingerprint: recovery.expected_manifest_fingerprint,
      action: 'approve_retry',
      approved_budget: FALLBACK_RECOVERY_BUDGET,
      acknowledge_possible_duplicate_charge:
        recovery.requires_unknown_charge_ack === true && chargeAcknowledged === true,
    }),
  })
}

export function confirmReportSnapshot(
  taskId: string,
  snapshotVersion: number,
): Promise<{ task_id: string; status: string }> {
  return api<{ task_id: string; status: string }>(
    `/api/tasks/${encodeURIComponent(taskId)}/confirm-report`,
    {
      method: 'POST',
      body: JSON.stringify({ snapshot_version: snapshotVersion }),
    },
  )
}

export function useReportVersions(
  taskId: string | undefined,
  options?: Omit<UseQueryOptions<ReportSnapshotSummary[]>, 'queryKey' | 'queryFn'>,
) {
  const enabled = taskId ? options?.enabled : false
  return useQuery({
    ...options,
    queryKey: reportV3Keys.versions(taskId ?? ''),
    queryFn: () => fetchReportVersions(taskId!),
    enabled,
  })
}

export function useReportVersion(
  taskId: string | undefined,
  version: number | undefined,
  options?: Omit<UseQueryOptions<ReportSnapshot>, 'queryKey' | 'queryFn'>,
) {
  const enabled = taskId && version ? options?.enabled : false
  return useQuery({
    ...options,
    queryKey: reportV3Keys.version(taskId ?? '', version ?? 0),
    queryFn: () => fetchReportVersion(taskId!, version!),
    enabled,
  })
}

export function useReportQuality(
  taskId: string | undefined,
  options?: Omit<UseQueryOptions<ReportQualityEvaluation>, 'queryKey' | 'queryFn'>,
) {
  const enabled = taskId ? options?.enabled : false
  return useQuery({
    ...options,
    queryKey: reportV3Keys.quality(taskId ?? ''),
    queryFn: () => fetchReportQuality(taskId!),
    enabled,
  })
}

export function useReportProgress(
  taskId: string | undefined,
  options?: Omit<UseQueryOptions<ReportGenerationProgress>, 'queryKey' | 'queryFn'>,
) {
  const enabled = Boolean(taskId && options?.enabled !== false)
  return useQuery({
    ...options,
    queryKey: reportV3Keys.progress(taskId ?? ''),
    queryFn: () => fetchReportProgress(taskId!),
    enabled,
    refetchInterval:
      options?.refetchInterval ??
      ((query) => (query.state.data?.status === 'running' ? 5000 : false)),
  })
}

export function useReportEvidenceIndex(
  taskId: string | undefined,
  version: number | undefined,
  options?: Omit<UseQueryOptions<ReportEvidenceIndexResponse>, 'queryKey' | 'queryFn'>,
) {
  const hasExactVersion = typeof version === 'number' && Number.isInteger(version) && version > 0
  const enabled = Boolean(taskId && hasExactVersion && options?.enabled !== false)
  return useQuery({
    ...options,
    queryKey: reportV3Keys.evidenceIndex(taskId ?? '', version ?? 0),
    queryFn: () => fetchReportEvidenceIndex(taskId!, version!),
    enabled,
  })
}

export function useRegenerateReportSection() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      taskId,
      sectionKey,
      payload,
    }: {
      taskId: string
      sectionKey: CanonicalReportSectionKey
      payload: RegenerateSectionRequest
    }) => regenerateReportSection(taskId, sectionKey, payload),
    onSuccess: (data, { taskId }) => {
      const artifactType = data.artifact.artifact_type
      void queryClient.invalidateQueries({
        queryKey: artifactKeys.index(taskId),
        exact: true,
      })
      void queryClient.invalidateQueries({
        queryKey: artifactKeys.detailType(taskId, artifactType),
      })
      void queryClient.invalidateQueries({
        queryKey: artifactKeys.versions(taskId, artifactType),
        exact: true,
      })
      void queryClient.invalidateQueries({
        queryKey: reportV3Keys.versions(taskId),
        exact: true,
      })
      void queryClient.invalidateQueries({
        queryKey: reportV3Keys.quality(taskId),
        exact: true,
      })
    },
  })
}

export function recheckReportQuality(
  taskId: string,
): Promise<{ task_id: string; status: string; publication_level: string; blocking_issue_codes: string[] }> {
  return api(`/api/tasks/${encodeURIComponent(taskId)}/report/recheck-quality`, { method: 'POST' })
}

export function useRecheckReportQuality() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (taskId: string) => recheckReportQuality(taskId),
    onSuccess: (_data, taskId) => {
      void queryClient.invalidateQueries({ queryKey: reportV3Keys.all(taskId) })
      void queryClient.invalidateQueries({ queryKey: taskKeys.detail(taskId), exact: true })
    },
  })
}

export function useConfirmReportSnapshot() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      taskId,
      snapshotVersion,
    }: {
      taskId: string
      snapshotVersion: number
    }) => confirmReportSnapshot(taskId, snapshotVersion),
    onSuccess: (_data, { taskId, snapshotVersion }) => {
      void queryClient.invalidateQueries({
        queryKey: taskKeys.detail(taskId),
        exact: true,
      })
      void queryClient.invalidateQueries({
        queryKey: reportKeys.detail(taskId),
        exact: true,
      })
      void queryClient.invalidateQueries({
        queryKey: reportV3Keys.versions(taskId),
        exact: true,
      })
      void queryClient.invalidateQueries({
        queryKey: reportV3Keys.version(taskId, snapshotVersion),
        exact: true,
      })
      void queryClient.invalidateQueries({
        queryKey: reportV3Keys.quality(taskId),
        exact: true,
      })
    },
  })
}
