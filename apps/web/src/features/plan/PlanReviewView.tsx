import { useEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, ArrowRight, Clock, RefreshCcw } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { MOError } from '@/api/client'
import { useRepoCandidates, useSelectRepoCandidates } from '@/api/repoDiscovery'
import {
  useApprovePlan,
  useEnsurePlanGeneration,
  useGeneratePlan,
  usePlan,
  usePlanGeneration,
  useReplan,
  useSubmitClarifications,
  useTask,
  taskKeys,
} from '@/api/tasks'
import { QueryState } from '@/components/common/QueryState'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { BlueprintEmptyState } from '@/components/common/visual'
import { WaitingGuide } from '@/components/common/visual/WaitingGuide'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { CTA_COPY } from '@/lib/uiCopy'
import { unansweredRequired, usePlanDraftStore } from '@/stores/planDraftStore'
import { isRubricValid, type PlanGenerationStatus } from '@/types/plan'

import { PlanCard } from './components/PlanCard'
import { PlanTodoRow } from './components/PlanTodoRow'
import { RepoCandidatePanel } from './components/RepoCandidatePanel'
import { RubricEditor } from './components/RubricEditor'
import { derivePlanReadiness } from './planReadiness'
import { buildPlanTodos, type PlanTodo, type PlanTodoId } from './planTodos'
import {
  canAutoStart,
  derivePlanLoadState,
  type PlanLoadState,
} from './planLoadState'

interface PlanReviewViewProps {
  taskId: string
}

export function PlanReviewView({ taskId }: PlanReviewViewProps) {
  const taskQuery = useTask(taskId)
  // GET /plan 404 alone does not mean "generating": it is checked against plan-generation
  // below. Poll only while a plan can still appear on its own.
  const queryClient = useQueryClient()
  const planQuery = usePlan(taskId, {
    retry: false,
    refetchInterval: (query) => {
      if (query.state.data) return false
      const state = queryClient.getQueryData<PlanGenerationStatus>(taskKeys.planGeneration(taskId))?.state
      // nothing will appear on its own after a failure: poll slowly until the user retries
      return state === 'failed' ? 15_000 : 3000
    },
  })
  const hasPlan = Boolean(planQuery.data)
  const generationQuery = usePlanGeneration(taskId, {
    enabled: !hasPlan,
    retry: false,
    refetchInterval: hasPlan ? false : 3000,
  })
  const ensureGeneration = useEnsurePlanGeneration()
  const [waitStartedAt, setWaitStartedAt] = useState(() => Date.now())
  const [now, setNow] = useState(() => Date.now())
  const autoStartedRef = useRef(false)
  // the mutation's own state records that the page asked the backend to start once
  const autoStartAttempted = ensureGeneration.status !== 'idle'
  useEffect(() => {
    if (hasPlan) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [hasPlan])
  const candidatesQuery = useRepoCandidates(taskId)
  const selectCandidates = useSelectRepoCandidates()
  const submitClarifications = useSubmitClarifications()
  const approvePlan = useApprovePlan()
  const generatePlan = useGeneratePlan()
  const replan = useReplan()
  const [openTodo, setOpenTodo] = useState<PlanTodoId | null>(null)
  const [repoSelection, setRepoSelection] = useState<{
    planId: string
    urls: string[]
  } | null>(null)
  const [reviewingPlanId, setReviewingPlanId] = useState<string | null>(null)
  const [decisionIssue, setDecisionIssue] = useState<{
    state: 'unknown' | 'submit-error' | 'conflict' | 'waiting'
    message: string
    planId: string
  } | null>(null)
  const [replanOpen, setReplanOpen] = useState(false)
  const [replanReason, setReplanReason] = useState('')
  const {
    rubricWeights,
    disabledStepIds,
    clarificationAnswers,
    initFromPlan,
    basePlan,
    adoptPlan,
    setRubricWeight,
    toggleStep,
    setClarificationAnswer,
  } = usePlanDraftStore()

  const task = taskQuery.data
  const serverPlan = planQuery.data
  const draftBase = basePlan?.task_id === taskId ? basePlan : null
  const plan = draftBase && draftBase.id !== serverPlan?.id ? draftBase : serverPlan
  const newerPlan = serverPlan && plan && serverPlan.id !== plan.id ? serverPlan : null
  const issue = decisionIssue?.planId === plan?.id &&
    (decisionIssue?.state !== 'waiting' || task?.status === 'WAITING_USER_APPROVAL') ? decisionIssue : null
  const decisionLocked = Boolean(newerPlan || (issue && issue.state !== 'submit-error')) || taskQuery.isError || planQuery.isError
  const decisionPending = approvePlan.isPending || submitClarifications.isPending || selectCandidates.isPending || generatePlan.isPending || replan.isPending
  const planNotFound =
    !plan && planQuery.isError && (planQuery.error as { status?: number } | null)?.status === 404
  const generation = generationQuery.data
  const loadState: PlanLoadState = derivePlanLoadState({
    hasPlan: Boolean(plan),
    planNotFound,
    planError: !plan && planQuery.isError && !planNotFound,
    generation,
    taskStatus: task?.status ?? generation?.task_status,
    waitedMs: Math.max(0, now - waitStartedAt),
    autoStartAttempted,
  })

  // A PLANNING task with no plan and nothing generating (e.g. created before the Agent
  // started plans itself): start it once. The backend call is idempotent.
  useEffect(() => {
    if (loadState !== 'starting' || autoStartAttempted || autoStartedRef.current) return
    autoStartedRef.current = true
    ensureGeneration.mutate(taskId)
  }, [autoStartAttempted, ensureGeneration, loadState, taskId])

  // The plan arrived from a background run: the task status moved on too.
  const planArrivedFor = useRef<string | null>(null)
  useEffect(() => {
    if (!plan || planArrivedFor.current === plan.id) return
    planArrivedFor.current = plan.id
    if (task && canAutoStart(task.status)) {
      void taskQuery.refetch()
      void candidatesQuery.refetch()
    }
  }, [candidatesQuery, plan, task, taskQuery])
  const candidates = newerPlan ? plan?.repo_candidates ?? [] : candidatesQuery.data?.candidates ?? plan?.repo_candidates ?? []

  useEffect(() => {
    if (!serverPlan) return
    initFromPlan(serverPlan)
  }, [initFromPlan, serverPlan])

  const selectedRepoUrls = useMemo(() => {
    if (!plan) return []
    if (repoSelection?.planId === plan.id) return repoSelection.urls
    return (newerPlan ? plan.repo_candidates : candidatesQuery.data?.candidates ?? plan.repo_candidates)
      .filter((candidate) => candidate.selected)
      .map((candidate) => candidate.repo_url)
  }, [candidatesQuery.data, newerPlan, plan, repoSelection])

  // Questions where the user chose 不知道 → 采用默认值 (sent with source=default).
  const [defaultedIds, setDefaultedIds] = useState<string[]>([])
  const answerClarification = (id: string, value: string, isDefault = false) => {
    setClarificationAnswer(id, value)
    setDefaultedIds((ids) => (isDefault ? [...new Set([...ids, id])] : ids.filter((x) => x !== id)))
  }
  const missingClarifications = useMemo(
    () =>
      plan
        ? unansweredRequired(plan.clarifying_questions, clarificationAnswers)
        : [],
    [clarificationAnswers, plan],
  )
  const readiness = task
    ? derivePlanReadiness({
        status: task.status,
        persistedRepoCount: task.repo_urls.length,
        locallySelectedRepoCount: selectedRepoUrls.length,
        repositorySelectionChanged: repoSelection?.planId === plan?.id &&
          (selectedRepoUrls.length !== task.repo_urls.length || selectedRepoUrls.some((url) => !task.repo_urls.includes(url))),
        missingRequiredClarifications: missingClarifications.length,
        rubricValid: isRubricValid(rubricWeights),
        blockingKind: task.blocking?.kind,
        researchMode: task.research_mode ?? 'repo',
      })
    : null
  const workflowPath = routePaths.tasks.section(taskId, 'workflow')
  const waitingForUser =
    task?.status === 'WAITING_USER_CLARIFICATION' ||
    task?.status === 'WAITING_USER_APPROVAL'

  const todos = useMemo(
    () =>
      buildPlanTodos({
        questionCount: plan?.clarifying_questions.length ?? 0,
        missingRequiredClarifications: missingClarifications.length,
        persistedRepoCount: task?.repo_urls.length ?? 0,
        locallySelectedRepoCount: selectedRepoUrls.length,
        candidateCount: candidates.length,
        rubricValid: isRubricValid(rubricWeights),
        researchMode: task?.research_mode ?? 'repo',
      }),
    [
      candidates.length,
      missingClarifications.length,
      plan?.clarifying_questions.length,
      rubricWeights,
      selectedRepoUrls.length,
      task?.repo_urls.length,
      task?.research_mode,
    ],
  )

  const currentTodo = readiness?.primaryAction === 'answer_clarifications' ? 'clarifications'
    : readiness?.primaryAction === 'confirm_repositories' ? 'repositories'
      : readiness?.primaryAction === 'fix_rubric' ? 'weights' : null
  const currentDecision = todos.find((todo) => todo.id === currentTodo)

  const recordDecisionError = (error: unknown, message: string) => {
    if (!plan) return
    const state = error instanceof MOError && error.status > 0 && error.status < 500
      ? (error.status === 409 ? 'conflict' : 'submit-error')
      : 'unknown'
    setDecisionIssue({ state, message, planId: plan.id })
  }

  const checkDecision = async () => {
    const [latestTask, latestPlan, latestCandidates] = await Promise.all([
      taskQuery.refetch(), planQuery.refetch(), candidatesQuery.refetch(),
    ])
    if (!latestTask.isSuccess || !latestPlan.isSuccess) return
    if (latestPlan.data.id !== plan?.id) return
    const taskChanged = latestTask.data.status !== task?.status ||
      latestTask.data.repo_urls.join('\n') !== task?.repo_urls.join('\n')
    if (taskChanged ||
      (issue?.state === 'conflict' && latestCandidates.isSuccess)) {
      setDecisionIssue(null)
    }
  }

  const toggleRepository = (repoUrl: string) => {
    if (!plan) return
    setRepoSelection({
      planId: plan.id,
      urls: selectedRepoUrls.includes(repoUrl)
        ? selectedRepoUrls.filter((value) => value !== repoUrl)
        : [...selectedRepoUrls, repoUrl],
    })
  }

  const confirmRepositories = async () => {
    // Backend only accepts a selection while the plan waits for the user; a stale
    // click during PLANNING would only produce a false error toast.
    if (!waitingForUser || decisionLocked || decisionPending) return
    if (selectedRepoUrls.length < 1 || selectedRepoUrls.length > 5) {
      setOpenTodo('repositories')
      return
    }
    setDecisionIssue(null)
    try {
      await selectCandidates.mutateAsync({
        taskId,
        payload: { selected_repo_urls: selectedRepoUrls },
      })
      toast.success('已确认调研仓库')
    } catch (error) {
      recordDecisionError(error, '确认仓库时')
    }
  }

  const sendClarifications = async () => {
    if (!plan || decisionLocked || decisionPending) return
    if (missingClarifications.length > 0) {
      setOpenTodo('clarifications')
      return
    }
    if (task?.status !== 'WAITING_USER_CLARIFICATION') {
      toast.info('计划还在生成，生成完成后再提交澄清。')
      return
    }
    setDecisionIssue(null)
    try {
      await submitClarifications.mutateAsync({
        taskId,
        payload: {
          answers: Object.entries(clarificationAnswers)
            .filter(([, answer]) => answer.trim())
            .map(([question_id, answer]) => ({
              question_id,
              answer,
              source: defaultedIds.includes(question_id) ? 'default' : 'user',
            })),
        },
      })
      toast.success('澄清已提交')
    } catch (error) {
      recordDecisionError(error, '提交澄清时')
    }
  }

  const approve = async () => {
    // 仅论文任务没有仓库也可以批准（后端同样只对 repo 模式要求 repo_urls）。
    if (!plan || reviewingPlanId !== plan.id || readiness?.primaryAction !== 'approve_plan' || decisionLocked || decisionPending) return
    setDecisionIssue(null)
    try {
      await approvePlan.mutateAsync({
        taskId,
        payload: {
          expected_plan_id: plan.id,
          rubric_weights: rubricWeights,
          disabled_step_ids: Array.from(disabledStepIds),
        },
      })
      setReviewingPlanId(null)
      setDecisionIssue({ state: 'waiting', message: '', planId: plan.id })
    } catch (error) {
      setReviewingPlanId(null)
      recordDecisionError(error, '批准计划时')
    }
  }

  // Questions can be answered while the plan is still generating; only submitting waits.
  const clarificationEditable = !decisionPending && !decisionLocked && ['WAITING_USER_CLARIFICATION', 'PLANNING', 'REPLANNING'].includes(task?.status ?? '')

  const regenerate = async () => {
    if (decisionLocked || decisionPending) return
    setDecisionIssue(null)
    try {
      await generatePlan.mutateAsync(taskId)
      toast.success('计划已重新生成')
    } catch (error) {
      recordDecisionError(error, '重新生成计划时')
    }
  }

  const keepWaiting = () => {
    setWaitStartedAt(Date.now())
    setNow(Date.now())
    void generationQuery.refetch()
    void planQuery.refetch()
  }

  const startGeneration = async () => {
    keepWaiting()
    try {
      if (canAutoStart(task?.status ?? generation?.task_status)) {
        await ensureGeneration.mutateAsync(taskId)
      } else {
        // other statuses go through POST /plan (joins a run already in flight)
        void generatePlan.mutateAsync(taskId).catch(() => {
          toast.error('暂时无法生成计划，请核对生成状态。')
        })
        window.setTimeout(() => void generationQuery.refetch(), 500)
      }
    } catch {
      toast.error('暂时无法启动规划，请核对生成状态。')
    }
  }

  const requestReplan = async () => {
    if (decisionLocked || decisionPending) return
    setDecisionIssue(null)
    try {
      await replan.mutateAsync({ taskId, payload: { reason: replanReason.trim() || null } })
      setReplanOpen(false)
      setReplanReason('')
      toast.success('已提交重规划请求')
    } catch (error) {
      setReplanOpen(false)
      recordDecisionError(error, '提交重规划时')
    }
  }

  const primaryAction = (() => {
    switch (readiness?.primaryAction) {
      case 'confirm_repositories':
        return {
          label: '确认调研仓库',
          onClick: () => void confirmRepositories(),
          disabled: decisionPending || decisionLocked || !waitingForUser || selectedRepoUrls.length < 1 || selectedRepoUrls.length > 5,
        }
      case 'answer_clarifications':
        return {
          label: '提交澄清',
          onClick: () => void sendClarifications(),
          disabled: missingClarifications.length > 0 || decisionPending || decisionLocked || task?.status !== 'WAITING_USER_CLARIFICATION',
        }
      case 'fix_rubric':
        return undefined
      case 'approve_plan':
        return { label: CTA_COPY.approve, onClick: () => plan && setReviewingPlanId(plan.id), disabled: decisionPending || decisionLocked }
      case 'open_workflow':
        return { label: '前往工作流', href: workflowPath }
      default:
        return undefined
    }
  })()

  if (!plan && !taskQuery.isError) {
    const waitedSeconds = Math.round(
      Math.max(now - waitStartedAt, (generation?.elapsed_seconds ?? 0) * 1000) / 1000,
    )
    if (loadState === 'failed') {
      return (
        <BlueprintEmptyState
          title="计划生成失败"
          description="后台未能生成计划。可重试生成。"
          icon={<AlertCircle className="h-5 w-5 text-m3-error" aria-hidden />}
          action={
            <Button size="sm" disabled={ensureGeneration.isPending || generatePlan.isPending} onClick={() => void startGeneration()}>
              重新生成计划
            </Button>
          }
        />
      )
    }
    if (loadState === 'not_started') {
      return (
        <BlueprintEmptyState
          title="计划还没有开始生成"
          description="这个任务还没有计划，后台也没有在生成。"
          icon={<AlertCircle className="h-5 w-5 text-m3-warn" aria-hidden />}
          action={
            <Button size="sm" disabled={ensureGeneration.isPending || generatePlan.isPending} onClick={() => void startGeneration()}>
              生成计划
            </Button>
          }
        />
      )
    }
    if (loadState === 'timeout') {
      return (
        <BlueprintEmptyState
          title="计划生成超时"
          description={`已等待 ${waitedSeconds} 秒仍没有计划，通常 10–30 秒就会完成。后台可能卡住了。`}
          icon={<Clock className="h-5 w-5 text-m3-warn" aria-hidden />}
          action={
            <div className="flex gap-2">
              <Button size="sm" disabled={ensureGeneration.isPending || generatePlan.isPending} onClick={() => void startGeneration()}>
                重试
              </Button>
              <Button size="sm" variant="outline" onClick={keepWaiting}>
                继续等待
              </Button>
            </div>
          }
        />
      )
    }
    if (loadState === 'starting' || loadState === 'generating' || loadState === 'slow') {
      return (
        <WaitingGuide
          className="my-12"
          variant="planning"
          title="正在生成研究计划"
          description={
            loadState === 'slow'
              ? `已等待 ${waitedSeconds} 秒，比平时慢，仍在生成。超过 2 分钟会提示重试。`
              : '通常 10–30 秒完成，生成后会自动显示。'
          }
        />
      )
    }
  }

  const renderTodo = (todo: PlanTodo) => (
    <>
      {todo.id === 'clarifications' && (
        <section className="space-y-4">
          {clarificationEditable && task?.status !== 'WAITING_USER_CLARIFICATION' && (
            <p className="m3-control-text text-m3-muted" data-testid="clarification-wait-note">计划还在生成，可以先选好答案，生成完成后再提交。</p>
          )}
          {plan?.clarifying_questions.map((question) => (
            <div key={question.id} className="m3-plan-q">
              <Label htmlFor={`question-${question.id}`}>
                {question.question}{question.required && !question.recommended_answer ? ' *' : ''}
              </Label>
              {question.why && <p className="m3-control-text text-m3-muted">{question.why}</p>}
              {question.options.length > 0 ? (
                <select
                  id={`question-${question.id}`}
                  className="m3-plan-select"
                  value={clarificationAnswers[question.id] ?? ''}
                  disabled={!clarificationEditable}
                  onChange={(event) => answerClarification(question.id, event.target.value)}
                >
                  <option value="">请选择</option>
                  {question.options.map((option) => <option key={option}>{option}</option>)}
                </select>
              ) : (
                <Input
                  id={`question-${question.id}`}
                  className="mt-2"
                  value={clarificationAnswers[question.id] ?? ''}
                  disabled={!clarificationEditable}
                  onChange={(event) => answerClarification(question.id, event.target.value)}
                />
              )}
              {question.recommended_answer && (
                <div className="m3-control-text mt-2 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className="m3-chip"
                    data-testid={`clarification-default-${question.id}`}
                    disabled={!clarificationEditable}
                    aria-pressed={defaultedIds.includes(question.id)}
                    onClick={() => answerClarification(question.id, question.recommended_answer ?? '', true)}
                  >
                    不知道，用默认值
                  </button>
                  <span className="text-m3-muted">
                    默认：{question.recommended_answer}
                    {defaultedIds.includes(question.id) || question.answer_source === 'default'
                      ? '（会作为假设写进简报和报告）'
                      : ''}
                  </span>
                </div>
              )}
            </div>
          ))}
          {plan?.clarifying_questions.length === 0 && <p className="m3-control-text">当前没有待回答的澄清问题。</p>}
        </section>
      )}
      {todo.id === 'repositories' && (
        <RepoCandidatePanel
          candidates={candidates}
          selectedRepoUrls={selectedRepoUrls}
          discoveryNote={candidatesQuery.data?.discovery_note ?? null}
          disabled={!waitingForUser || decisionPending || decisionLocked}
          onToggle={toggleRepository}
        />
      )}
      {todo.id === 'weights' && (
        <RubricEditor
          weights={rubricWeights}
          editable={task?.status === 'WAITING_USER_APPROVAL' && !decisionPending && !decisionLocked}
          onChange={setRubricWeight}
        />
      )}
    </>
  )

  return (
    <QueryState
      isLoading={taskQuery.isLoading || planQuery.isLoading || (!plan && loadState === 'loading')}
      isError={planQuery.isError || taskQuery.isError || loadState === 'error'}
      error={taskQuery.error ?? planQuery.error}
      hasData={Boolean(plan && task)}
      onRetry={() => {
        void taskQuery.refetch()
        void planQuery.refetch()
      }}
      isEmpty={!plan}
      emptyTitle="暂无计划"
      emptyDescription="计划尚未生成。"
    >
      {task && plan && (
        <div className="min-w-0">
          <PlanCard
            summary={plan.task_summary.trim().replace(/\s+/g, ' ') === task.goal.trim().replace(/\s+/g, ' ')
              ? null
              : plan.task_summary}
            steps={plan.proposed_steps}
            disabledStepIds={disabledStepIds}
            editable={task.status === 'WAITING_USER_APPROVAL' && !decisionPending && !decisionLocked}
            onToggleStep={toggleStep}
            blocker={readiness?.blocker ?? null}
            primary={primaryAction}
            current={(newerPlan || issue || currentDecision || readiness?.primaryAction === 'approve_plan' || task.status === 'PLAN_APPROVED') ? (
              <>
                {newerPlan && <ActionFeedback
                  state={issue?.state ?? 'stale'}
                  title={issue ? (issue.state === 'waiting' ? '批准已提交，发现新版本计划' : undefined) : '发现新版本计划'}
                  description={`${issue ? '已读取新版本计划。' : ''}原计划的权重、步骤和答案草稿已保留；载入会替换草稿，旧版暂不能提交。`}
                  action={<div className="m3-fixed-task-actions">
                    <Button variant="outline" onClick={() => {
                      adoptPlan(newerPlan)
                      setDecisionIssue(null)
                      setReviewingPlanId(null)
                      setRepoSelection(null)
                      setDefaultedIds([])
                    }}>载入新计划并替换草稿</Button>
                    <Button variant="ghost" onClick={() => void checkDecision()}>核对状态</Button>
                  </div>}
                />}
                {!newerPlan && issue && (issue.state !== 'waiting' || task.status === 'WAITING_USER_APPROVAL') && <ActionFeedback
                  state={issue.state}
                  title={issue.state === 'waiting' ? '批准已提交，等待服务端确认' : undefined}
                  description={issue.state === 'unknown'
                    ? `${issue.message}暂时无法确认结果。请核对当前计划，输入已保留。`
                    : issue.state === 'conflict'
                      ? `${issue.message}发现计划状态变化。请读取最新计划后继续。`
                      : issue.state === 'submit-error' ? `${issue.message}请求未完成，输入已保留。` : undefined}
                  action={decisionLocked && <Button variant="outline" onClick={() => void checkDecision()}>核对状态</Button>}
                />}
                {currentDecision && <div className="m3-task-decision-body">
                  {currentDecision.id === 'clarifications' && <h3>澄清研究范围</h3>}
                  {renderTodo(currentDecision)}
                </div>}
                {!decisionLocked && readiness?.primaryAction === 'approve_plan' && <p>计划已可审阅。批准后可前往工作流开始执行。</p>}
                {!newerPlan && task.status === 'PLAN_APPROVED' && task.blocking?.kind !== 'report_recovery' && <p>计划已批准，可以进入工作流开始执行。</p>}
              </>
            ) : null}
            sideFooter={
              <>
                <div className="m3-plan-side-actions">
                  <button type="button" className="m3-btn m3-btn--outlined m3-btn--block" disabled={decisionPending || decisionLocked} onClick={() => void regenerate()}>
                    <RefreshCcw aria-hidden />
                    重新生成计划
                  </button>
                  <button type="button" className="m3-btn m3-btn--text m3-btn--block" disabled={decisionPending || decisionLocked} onClick={() => setReplanOpen(true)}>
                    请求重规划
                  </button>
                </div>
                <details className="m3-plan-bg">
                  <summary>背景、未知项与风险</summary>
                  <h3>已确认上下文</h3>
                  <ul>
                    {plan.confirmed_context.map((item) => <li key={item}>{item}</li>)}
                  </ul>
                  {plan.unknowns.length > 0 && (
                    <>
                      <h3>未知项</h3>
                      <ul>
                        {plan.unknowns.map((item) => <li key={item}>{item}</li>)}
                      </ul>
                    </>
                  )}
                  {plan.risk_summary.length > 0 && (
                    <>
                      <h3 className="is-risk">风险摘要</h3>
                      <ul>
                        {plan.risk_summary.map((item) => <li key={item}>{item}</li>)}
                      </ul>
                    </>
                  )}
                </details>
              </>
            }
          >
            {todos.filter((todo) => todo.id !== currentTodo).map((todo) => (
              <PlanTodoRow
                key={todo.id}
                todo={todo}
                open={openTodo === todo.id}
                onToggle={() => setOpenTodo((current) => (current === todo.id ? null : todo.id))}
              >
                {renderTodo(todo)}
              </PlanTodoRow>
            ))}
          </PlanCard>

          <Dialog open={reviewingPlanId === plan.id} onOpenChange={(open) => !open && setReviewingPlanId(null)}>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>确认批准计划？</DialogTitle>
                <DialogDescription>批准后仅解锁工作流；执行仍需在工作流中显式开始，高风险节点仍会拦截审批。</DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button variant="outline" onClick={() => setReviewingPlanId(null)}>取消</Button>
                <Button disabled={decisionPending || decisionLocked || readiness?.primaryAction !== 'approve_plan'} onClick={() => void approve()}>
                  批准计划<ArrowRight className="h-4 w-4" aria-hidden />
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>

          <Dialog open={replanOpen} onOpenChange={setReplanOpen}>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>请求重规划</DialogTitle>
                <DialogDescription>重规划会返回计划审批阶段，不会绕过当前执行与审批状态。</DialogDescription>
              </DialogHeader>
              <Input value={replanReason} onChange={(event) => setReplanReason(event.target.value)} placeholder="重规划原因（可选）" />
              <DialogFooter>
                <Button variant="outline" onClick={() => setReplanOpen(false)}>取消</Button>
                <Button disabled={replan.isPending} onClick={() => void requestReplan()}>确认重规划</Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        </div>
      )}
    </QueryState>
  )
}
