import { useEffect, useMemo, useState } from 'react'
import { ArrowRight, RefreshCcw } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { useRepoCandidates, useSelectRepoCandidates } from '@/api/repoDiscovery'
import {
  useApprovePlan,
  useGeneratePlan,
  usePlan,
  useReplan,
  useSubmitClarifications,
  useTask,
} from '@/api/tasks'
import { QueryState } from '@/components/common/QueryState'
import { SectionTabs } from '@/components/common/SectionTabs'
import { TaskStatusBadge } from '@/components/common/StatusBadge'
import { StatusGuide } from '@/components/common/StatusGuide'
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
import { CTA_COPY, PAGE_GUIDE_COPY } from '@/lib/uiCopy'
import { unansweredRequired, usePlanDraftStore } from '@/stores/planDraftStore'
import { isRubricValid } from '@/types/plan'

import { PlanReadiness } from './components/PlanReadiness'
import { PlanStepList } from './components/PlanStepList'
import { RepoCandidatePanel } from './components/RepoCandidatePanel'
import { RubricEditor } from './components/RubricEditor'
import { derivePlanReadiness } from './planReadiness'

interface PlanReviewViewProps {
  taskId: string
}

type PlanSection = 'clarifications' | 'repositories' | 'steps' | 'weights'

export function PlanReviewView({ taskId }: PlanReviewViewProps) {
  const navigate = useNavigate()
  const taskQuery = useTask(taskId)
  // 计划还在后台生成时接口返回 404：每 3 秒轮询，直到计划出现。
  const planQuery = usePlan(taskId, {
    retry: false,
    refetchInterval: (query) => (query.state.data ? false : 3000),
  })
  const candidatesQuery = useRepoCandidates(taskId)
  const selectCandidates = useSelectRepoCandidates()
  const submitClarifications = useSubmitClarifications()
  const approvePlan = useApprovePlan()
  const generatePlan = useGeneratePlan()
  const replan = useReplan()
  const [activeSection, setActiveSection] = useState<PlanSection>('steps')
  const [repoSelection, setRepoSelection] = useState<{
    planId: string
    urls: string[]
  } | null>(null)
  const [approveOpen, setApproveOpen] = useState(false)
  const [replanOpen, setReplanOpen] = useState(false)
  const [replanReason, setReplanReason] = useState('')
  const {
    rubricWeights,
    disabledStepIds,
    clarificationAnswers,
    initFromPlan,
    setRubricWeight,
    toggleStep,
    setClarificationAnswer,
  } = usePlanDraftStore()

  const task = taskQuery.data
  const plan = planQuery.data
  const planGenerating =
    !plan && planQuery.isError && (planQuery.error as { status?: number } | null)?.status === 404
  const candidates = candidatesQuery.data?.candidates ?? plan?.repo_candidates ?? []

  useEffect(() => {
    if (!plan) return
    initFromPlan(plan)
  }, [initFromPlan, plan])

  const selectedRepoUrls = useMemo(() => {
    if (!plan) return []
    if (repoSelection?.planId === plan.id) return repoSelection.urls
    return plan.repo_candidates
      .filter((candidate) => candidate.selected)
      .map((candidate) => candidate.repo_url)
  }, [plan, repoSelection])

  const missingClarifications = useMemo(
    () =>
      plan
        ? unansweredRequired(plan.clarifying_questions, clarificationAnswers)
        : [],
    [clarificationAnswers, plan],
  )
  const highRiskSteps =
    plan?.proposed_steps.filter(
      (step) => step.risk_level === 'high' || step.requires_approval,
    ) ?? []
  const readiness = task
    ? derivePlanReadiness({
        status: task.status,
        persistedRepoCount: task.repo_urls.length,
        locallySelectedRepoCount: selectedRepoUrls.length,
        missingRequiredClarifications: missingClarifications.length,
        rubricValid: isRubricValid(rubricWeights),
        blockingKind: task.blocking?.kind,
      })
    : null
  const workflowPath = routePaths.tasks.section(taskId, 'workflow')
  const waitingForUser =
    task?.status === 'WAITING_USER_CLARIFICATION' ||
    task?.status === 'WAITING_USER_APPROVAL'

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
    if (!waitingForUser) return
    if (selectedRepoUrls.length < 1 || selectedRepoUrls.length > 5) {
      setActiveSection('repositories')
      return
    }
    try {
      await selectCandidates.mutateAsync({
        taskId,
        payload: { selected_repo_urls: selectedRepoUrls },
      })
      toast.success('已确认调研仓库')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '确认仓库失败')
    }
  }

  const sendClarifications = async () => {
    if (!plan) return
    if (missingClarifications.length > 0) {
      setActiveSection('clarifications')
      return
    }
    if (task?.status !== 'WAITING_USER_CLARIFICATION') {
      toast.info('计划还在生成，生成完成后再提交澄清。')
      return
    }
    try {
      await submitClarifications.mutateAsync({
        taskId,
        payload: {
          answers: Object.entries(clarificationAnswers).map(([question_id, answer]) => ({
            question_id,
            answer,
          })),
        },
      })
      toast.success('澄清已提交')
    } catch (error) {
      // 答案保存在草稿里不会丢；409 多半是计划还在后台生成。
      const message = error instanceof Error ? error.message : '提交澄清失败'
      toast.error(/planning|409/i.test(message) ? '计划仍在生成，答案已保留，请稍候再提交' : message)
      void planQuery.refetch()
      void taskQuery.refetch()
    }
  }

  const approve = async () => {
    if (!plan || !isRubricValid(rubricWeights) || task?.repo_urls.length === 0) return
    try {
      await approvePlan.mutateAsync({
        taskId,
        payload: {
          rubric_weights: rubricWeights,
          disabled_step_ids: Array.from(disabledStepIds),
        },
      })
      setApproveOpen(false)
      toast.success('计划已批准；请在工作流中显式开始执行')
      navigate(workflowPath)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '批准计划失败')
    }
  }

  // Questions can be answered while the plan is still generating; only submitting waits.
  const clarificationEditable = ['WAITING_USER_CLARIFICATION', 'PLANNING', 'REPLANNING'].includes(task?.status ?? '')

  const regenerate = async () => {
    try {
      await generatePlan.mutateAsync(taskId)
      toast.success('计划已重新生成')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '重新生成失败')
    }
  }

  const requestReplan = async () => {
    try {
      await replan.mutateAsync({ taskId, payload: { reason: replanReason.trim() || null } })
      setReplanOpen(false)
      setReplanReason('')
      toast.success('已提交重规划请求')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '重规划失败')
    }
  }

  const primaryAction = (() => {
    switch (readiness?.primaryAction) {
      case 'confirm_repositories':
        return {
          label: selectedRepoUrls.length > 0 ? '确认调研仓库' : '选择调研仓库',
          onClick:
            selectedRepoUrls.length > 0
              ? () => void confirmRepositories()
              : () => setActiveSection('repositories'),
          disabled: selectCandidates.isPending || !waitingForUser,
        }
      case 'answer_clarifications':
        return {
          label: missingClarifications.length > 0 ? '回答澄清问题' : '提交澄清',
          onClick:
            missingClarifications.length > 0
              ? () => setActiveSection('clarifications')
              : () => void sendClarifications(),
          disabled: submitClarifications.isPending,
        }
      case 'fix_rubric':
        return { label: '调整评分权重', onClick: () => setActiveSection('weights') }
      case 'approve_plan':
        return { label: CTA_COPY.approve, onClick: () => setApproveOpen(true) }
      case 'open_workflow':
        return { label: CTA_COPY.viewWorkflow, href: workflowPath }
      default:
        return undefined
    }
  })()

  return (
    <QueryState
      isLoading={taskQuery.isLoading || planQuery.isLoading || planGenerating}
      isError={taskQuery.isError || (planQuery.isError && !planGenerating)}
      error={taskQuery.error ?? planQuery.error}
      onRetry={() => {
        void taskQuery.refetch()
        void planQuery.refetch()
      }}
      isEmpty={!plan}
      emptyTitle="暂无计划"
      emptyDescription="计划尚未生成。"
    >
      {task && plan && (
        <div className="mo-page-shell min-w-0 py-6">
          <StatusGuide
            title={PAGE_GUIDE_COPY.planReview.title}
            whatNow={PAGE_GUIDE_COPY.planReview.whatNow}
            blockReason={readiness?.blocker ?? undefined}
            severity={readiness?.blocker ? 'warning' : undefined}
            primaryAction={primaryAction}
            statusBadge={<TaskStatusBadge status={task.status} />}
            ornament="research-flow"
            ornamentLabel={false}
          />

          <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1fr)_18rem]">
            <div className="min-w-0 border-t-2 border-blue-700 pt-5">
              <PlanReadiness
                status={task.status}
                persistedRepoCount={task.repo_urls.length}
                locallySelectedRepoCount={selectedRepoUrls.length}
                missingRequiredClarifications={missingClarifications.length}
                rubricValid={isRubricValid(rubricWeights)}
                highRiskStepCount={highRiskSteps.length}
              />

              <SectionTabs
                tabs={[
                  { id: 'clarifications', label: '澄清问题', count: plan.clarifying_questions.length },
                  { id: 'repositories', label: '候选仓库', count: candidates.length },
                  { id: 'steps', label: '计划步骤', count: plan.proposed_steps.length },
                  { id: 'weights', label: '评分权重' },
                ]}
                activeTab={activeSection}
                onTabChange={(value) => setActiveSection(value as PlanSection)}
              />

              <div className="mt-5">
                {activeSection === 'clarifications' && (
                  <section className="space-y-4" aria-labelledby="clarifications-title">
                    <h2 id="clarifications-title" className="text-base font-semibold">澄清问题</h2>
                    {clarificationEditable && task?.status !== 'WAITING_USER_CLARIFICATION' && (
                      <p className="text-xs text-[var(--mo-ink-muted)]" data-testid="clarification-wait-note">计划还在生成，可以先选好答案，生成完成后再提交。</p>
                    )}
                    {plan.clarifying_questions.length === 0 ? (
                      <p className="text-sm text-[var(--mo-ink-muted)]">当前没有待回答的澄清问题。</p>
                    ) : (
                      plan.clarifying_questions.map((question) => (
                        <div key={question.id} className="border border-[var(--mo-line)] p-3">
                          <Label htmlFor={`question-${question.id}`}>
                            {question.question}{question.required ? ' *' : ''}
                          </Label>
                          {question.options.length > 0 ? (
                            <select
                              id={`question-${question.id}`}
                              className="mt-2 h-9 w-full border border-input bg-background px-3 text-sm"
                              value={clarificationAnswers[question.id] ?? ''}
                              disabled={!clarificationEditable}
                              onChange={(event) => setClarificationAnswer(question.id, event.target.value)}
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
                              onChange={(event) => setClarificationAnswer(question.id, event.target.value)}
                            />
                          )}
                        </div>
                      ))
                    )}
                  </section>
                )}
                {activeSection === 'repositories' && (
                  <RepoCandidatePanel
                    candidates={candidates}
                    selectedRepoUrls={selectedRepoUrls}
                    discoveryNote={candidatesQuery.data?.discovery_note ?? null}
                    disabled={!waitingForUser}
                    pending={selectCandidates.isPending}
                    onToggle={toggleRepository}
                    onConfirm={() => void confirmRepositories()}
                  />
                )}
                {activeSection === 'steps' && (
                  <PlanStepList
                    steps={plan.proposed_steps}
                    disabledStepIds={disabledStepIds}
                    editable={task.status === 'WAITING_USER_APPROVAL'}
                    onToggle={toggleStep}
                  />
                )}
                {activeSection === 'weights' && (
                  <RubricEditor
                    weights={rubricWeights}
                    editable={task.status === 'WAITING_USER_APPROVAL'}
                    onChange={setRubricWeight}
                  />
                )}
              </div>
            </div>

            <aside className="border-l border-blue-200 pl-5">
              <p className="font-mono text-xs uppercase text-blue-700">PLAN CONTEXT</p>
              <h2 className="mt-2 font-semibold">已确认上下文</h2>
              <ul className="mt-2 list-inside list-disc space-y-1 text-sm text-[var(--mo-ink-muted)]">
                {plan.confirmed_context.map((item) => <li key={item}>{item}</li>)}
              </ul>
              {plan.unknowns.length > 0 && (
                <>
                  <h2 className="mt-5 font-semibold">未知项</h2>
                  <ul className="mt-2 list-inside list-disc space-y-1 text-sm text-[var(--mo-ink-muted)]">
                    {plan.unknowns.map((item) => <li key={item}>{item}</li>)}
                  </ul>
                </>
              )}
              {plan.risk_summary.length > 0 && (
                <>
                  <h2 className="mt-5 font-semibold text-amber-800">风险摘要</h2>
                  <ul className="mt-2 list-inside list-disc space-y-1 text-sm text-[var(--mo-ink-muted)]">
                    {plan.risk_summary.map((item) => <li key={item}>{item}</li>)}
                  </ul>
                </>
              )}
              <div className="mt-6 space-y-2 border-t border-[var(--mo-line)] pt-4">
                <Button type="button" variant="outline" className="w-full" disabled={generatePlan.isPending} onClick={() => void regenerate()}>
                  <RefreshCcw className="h-4 w-4" aria-hidden />
                  重新生成计划
                </Button>
                <Button type="button" variant="outline" className="w-full" onClick={() => setReplanOpen(true)}>
                  请求重规划
                </Button>
              </div>
            </aside>
          </div>

          <Dialog open={approveOpen} onOpenChange={setApproveOpen}>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>确认批准计划？</DialogTitle>
                <DialogDescription>批准后仅解锁工作流；执行仍需在工作流中显式开始，高风险节点仍会拦截审批。</DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button variant="outline" onClick={() => setApproveOpen(false)}>取消</Button>
                <Button disabled={approvePlan.isPending} onClick={() => void approve()}>
                  确认批准<ArrowRight className="h-4 w-4" aria-hidden />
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
