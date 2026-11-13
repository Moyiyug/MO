import { useEffect, useId, useRef } from 'react'
import { skipToken, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { MOError } from '@/api/client'
import { approveRegenerationPlan, createRegenerationPlan } from '@/api/reportV3'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import type { RegenerateArtifactRequest, RegenerationPlan, RegenerationPlanCreate, RegenerationResult } from '@/types'
import { regenerationCacheKeys, regenerationDraftKey, useRegenerationUiStore, type RegenerationStage } from '@/stores/regenerationUiStore'
import { ReportRegenerationPreview } from './RegenerationPlanPreview'
import { regenerationNextStep } from '../readerContract'

/** Client drafts survive task route changes. Server response objects have a single Query cache. */
export function useRegenerationFlow({
  taskId, targetKind, targetKey, baseVersion, reportVersion, onExecute, onComplete, onReloadBase,
}: {
  taskId: string
  targetKind: 'artifact' | 'section'
  targetKey: string
  baseVersion: number
  reportVersion?: number
  onExecute: (payload: RegenerateArtifactRequest) => Promise<RegenerationResult>
  /** Return true only when the foreground consumer has shown/selected this result. */
  onComplete: (result: RegenerationResult) => boolean
  onReloadBase?: () => Promise<{ baseVersion: number; reportVersion: number }>
}) {
  const key = regenerationDraftKey(taskId, targetKind, targetKey)
  const draft = useRegenerationUiStore((state) => state.drafts[key])
  const queryClient = useQueryClient()
  const feedbackId = useId()
  const mounted = useRef(false)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  useEffect(() => {
    useRegenerationUiStore.getState().ensure({ taskId, targetKind, targetKey, baseVersion, reportVersion })
  }, [taskId, targetKind, targetKey, baseVersion, reportVersion])
  const preview = useMutation({ mutationFn: (payload: RegenerationPlanCreate) => createRegenerationPlan(taskId, payload) })
  const approval = useMutation({ mutationFn: ({ plan, requestKey }: { plan: RegenerationPlan; requestKey: string }) => approveRegenerationPlan(taskId, plan, `${requestKey}:approve`) })
  const planQuery = useQuery<RegenerationPlan>({ queryKey: regenerationCacheKeys.plan(taskId, draft?.planId ?? ''), queryFn: skipToken, gcTime: Infinity })
  const resultQuery = useQuery<RegenerationResult>({ queryKey: regenerationCacheKeys.result(taskId, draft?.resultKey ?? ''), queryFn: skipToken, gcTime: Infinity })
  const plan = planQuery.data
  const result = resultQuery.data
  const busy = Boolean(draft?.pending)
  const issue = draft?.issue
  const locked = Boolean(draft?.request)

  const update = (patch: Partial<NonNullable<typeof draft>>) => {
    if (draft) useRegenerationUiStore.getState().update(key, draft.instance, patch)
  }
  const discard = () => {
    const current = useRegenerationUiStore.getState().drafts[key]
    if (current && !current.pending && current.issue?.state !== 'unknown') useRegenerationUiStore.getState().remove(key, current.instance)
  }
  const revealResult = () => {
    if (!draft || !result) return
    if (onComplete(result)) useRegenerationUiStore.getState().remove(key, draft.instance)
  }

  async function perform(stage: RegenerationStage) {
    const current = useRegenerationUiStore.getState().drafts[key]
    if (!current || current.pending || current.resultKey || (current.issue?.state === 'unknown' && current.issue.stage !== stage)) return
    const write = (patch: Partial<typeof current>) => useRegenerationUiStore.getState().update(key, current.instance, patch)
    let request = current.request
    if (!request) {
      if (stage !== 'preview' || !current.feedback.trim() || !reportVersion) return
      const requestKey = createIdempotencyKey(`${targetKind}:${targetKey}`)
      request = {
        preview: { base_version: current.reportVersion ?? reportVersion, ...(targetKind === 'artifact' ? { artifact_base_version: current.baseVersion } : {}), target_kind: targetKind, target_key: targetKey, feedback: current.feedback.trim(), ...(current.category ? { feedback_category: current.category } : {}), idempotency_key: `${requestKey}:preview` },
        execution: { base_version: current.baseVersion, feedback: current.feedback.trim(), ...(current.category ? { feedback_category: current.category } : {}), idempotency_key: requestKey },
      }
    }
    const activePlan = current.planId ? queryClient.getQueryData<RegenerationPlan>(regenerationCacheKeys.plan(taskId, current.planId)) : undefined
    if (stage !== 'preview' && !activePlan) return
    if (stage === 'execute' && activePlan?.status !== 'approved') return
    if (stage === 'execute' && !request.execution.approved_regeneration_plan_id) {
      request = { ...request, execution: { ...request.execution, approved_regeneration_plan_id: activePlan!.id, expected_plan_fingerprint: activePlan!.fingerprint } }
    }
    // Synchronous store lock prevents a second observer/remount from starting this operation.
    write({ request, pending: stage, issue: null })
    queryClient.setQueryDefaults(regenerationCacheKeys.all(taskId), { gcTime: Infinity })
    try {
      if (stage === 'preview' || stage === 'approve') {
        const next = stage === 'preview'
          ? await preview.mutateAsync(request.preview)
          : await approval.mutateAsync({ plan: activePlan!, requestKey: request.execution.idempotency_key })
        queryClient.setQueryData(regenerationCacheKeys.plan(taskId, next.id), next)
        write({ planId: next.id, pending: null })
      } else {
        const received = await onExecute(request.execution)
        queryClient.setQueryData(regenerationCacheKeys.result(taskId, request.execution.idempotency_key), received)
        write({ resultKey: request.execution.idempotency_key, pending: null })
        // The old route's callback must never pull a reader back after navigation.
        if (mounted.current && useRegenerationUiStore.getState().drafts[key]?.instance === current.instance && onComplete(received)) {
          useRegenerationUiStore.getState().remove(key, current.instance)
        }
      }
    } catch (error) {
      const needsReview = error instanceof MOError && error.errorCode === 'GENERATION_NEEDS_REVIEW'
      // A rejected reconciliation is not a receipt for the original accepted work.
      const unresolved = needsReview || current.issue?.state === 'unknown'
      const state = unresolved ? 'unknown' : error instanceof MOError && error.status > 0 && error.status < 500
        ? error.status === 409 ? 'conflict' : 'submit-error' : 'unknown'
      const scopeError = error instanceof MOError && ['RESEARCH_REPLAN_REQUIRED', 'FULL_REGENERATION_REQUIRED'].includes(error.errorCode)
      write({ pending: null, issue: { state, stage, description: needsReview ? '服务端尚未确认此前生成已完整发布，可能仍在处理或需要检查。原请求与批准身份已锁定；请稍后核对本次结果，不会开始新的生成。' : scopeError && !unresolved ? regenerationNextStep(error.errorCode) : state === 'unknown'
        ? '暂时无法确认结果。反馈与本次请求已保留；不会自动再次执行。核对操作只使用本次相同请求。'
        : state === 'conflict' ? '服务端版本或批准对象已变化。原反馈已保留，请核对最新版本后重新预览。'
          : '本次操作未完成，反馈已保留。请核对范围与审批条件后重试。' } })
    }
  }

  const reset = () => {
    const current = useRegenerationUiStore.getState().drafts[key]
    if (current && !current.pending && current.issue?.state !== 'unknown') {
      useRegenerationUiStore.getState().update(key, current.instance, { request: null, planId: null, issue: null })
    }
  }
  const reloadBase = async () => {
    const current = useRegenerationUiStore.getState().drafts[key]
    if (!current || current.pending || current.issue?.state !== 'conflict' || !onReloadBase) return
    const write = (patch: Partial<typeof current>) => useRegenerationUiStore.getState().update(key, current.instance, patch)
    write({ pending: 'rebase' })
    try { const latest = await onReloadBase(); write({ ...latest, request: null, planId: null, issue: null, pending: null }) }
    catch { write({ pending: null, issue: { state: 'conflict', stage: 'preview', description: '最新版本读取失败，原反馈和请求仍保留。请重试核对。' } }) }
  }

  const content = result ? <ActionFeedback state="success" title="新版本已生成" description={`产物版本 ${result.artifact.version} · 报告版本 ${result.snapshot.version}。此前的反馈与历史仍保留。`} action={<Button onClick={revealResult}>查看新版本</Button>} /> : <div className="m3-regeneration-flow">
    <div className="m3-regeneration-steps" aria-label="再生成步骤">
      {['说明修改', '核对范围并批准', '显式执行'].map((label, index) => <span key={label} aria-current={(plan?.status === 'approved' ? 2 : plan ? 1 : 0) === index ? 'step' : undefined}>{label}</span>)}
    </div>
    <Label htmlFor={feedbackId}>再生成反馈</Label>
    <Textarea id={feedbackId} value={draft?.feedback ?? ''} disabled={!draft || busy || locked} onChange={(event) => update({ feedback: event.target.value })} placeholder="明确说明需要补强、更正或保留的内容" />
    <label className="m3-field">修改重点（可选）
      <select aria-label="修改重点" disabled={!draft || busy || locked} value={draft?.category ?? ''} onChange={(event) => update({ category: (event.target.value || undefined) as RegenerateArtifactRequest['feedback_category'] })}>
        <option value="">由反馈说明</option><option value="accuracy">准确性</option><option value="evidence_boundary">证据边界</option><option value="depth">讲解深度</option><option value="examples">补充例子</option>
        {targetKind === 'section' && <><option value="structure">章节结构</option><option value="repetition">精简重复</option></>}
      </select>
    </label>
    {issue && <ActionFeedback state={issue.state} description={issue.description} action={<>
      {issue.state === 'unknown' && <Button disabled={busy} onClick={() => void perform(issue.stage)}>{issue.stage === 'execute' ? '核对本次执行结果' : '核对本次计划状态'}</Button>}
      {issue.state === 'submit-error' && <Button disabled={busy} onClick={() => void perform(issue.stage)}>重试本次操作</Button>}
      {issue.state === 'conflict' && onReloadBase && <Button disabled={busy} onClick={() => void reloadBase()}>核对最新版本并保留反馈</Button>}
    </>} />}
    {busy && <ActionFeedback state="pending" description={draft?.pending === 'execute' ? '正在创建新版本。可以离开此页，返回后继续核对本次结果。' : '正在核对服务端计划。可以关闭，返回后继续本次操作。'} />}
    {plan && <ReportRegenerationPreview plan={plan} pending={busy || Boolean(issue)} onApprove={() => void perform('approve')} onExecute={() => void perform('execute')} />}
    {plan && !['proposed', 'approved'].includes(plan.status) && <ActionFeedback state="waiting" description="本计划已被领取、完成或替代，请核对历史版本。此处不会再次执行。" />}
    {!plan && <Button disabled={!draft?.feedback.trim() || !reportVersion || busy || Boolean(issue)} onClick={() => void perform('preview')}>预览再生成计划</Button>}
    {locked && !busy && issue?.state !== 'unknown' && issue?.state !== 'conflict' && <Button variant="ghost" onClick={reset}>修改反馈并重新预览</Button>}
  </div>
  return { busy, content, discard, baseVersion: draft?.baseVersion ?? baseVersion, canDiscard: !busy && issue?.state !== 'unknown' }
}
