import { useState } from 'react'
import * as Collapsible from '@radix-ui/react-collapsible'
import { ChevronDown, History, Sparkles } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { useMetaDefaults } from '@/api/meta'
import { useCreateTask, useGeneratePlan } from '@/api/tasks'
import { StatusGuide } from '@/components/common/StatusGuide'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { PAGE_GUIDE_COPY } from '@/lib/uiCopy'
import { parseRepoUrls, validateRepoUrlList } from '@/lib/repoValidation'
import {
  DEFAULT_PERMISSIONS,
  type OutputLanguage,
  type TaskPermissions,
} from '@/types'

const GOAL_EXAMPLES = [
  '对比 LangChain 与 LlamaIndex 的工程成熟度与可复现性',
  '调研主流 RAG 框架在私有知识库场景中的选型建议',
  '分析论文仓库的复现风险与下一步实验计划',
]

export function TaskCreateView() {
  const navigate = useNavigate()
  const createTask = useCreateTask()
  const generatePlan = useGeneratePlan()
  const [goal, setGoal] = useState('')
  const [repoText, setRepoText] = useState('')
  const [paperText, setPaperText] = useState('')
  const [template, setTemplate] = useState('')
  const [outputLanguage, setOutputLanguage] = useState<OutputLanguage>('zh')
  const metaDefaults = useMetaDefaults()
  const [permissionsOverride, setPermissionsOverride] = useState<TaskPermissions | null>(null)
  const basePermissions = metaDefaults.data?.permissions ?? DEFAULT_PERMISSIONS
  const permissions = permissionsOverride ?? basePermissions
  const setPermissions = (update: (current: TaskPermissions) => TaskPermissions) => {
    setPermissionsOverride((current) => update(current ?? basePermissions))
  }
  const [formError, setFormError] = useState<string | null>(null)
  const isSubmitting = createTask.isPending || generatePlan.isPending
  const guide = PAGE_GUIDE_COPY.taskCreate

  const togglePermission = (key: keyof Omit<TaskPermissions, 'max_runtime_minutes'>) => {
    setPermissions((current) => ({ ...current, [key]: !current[key] }))
  }

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setFormError(null)
    const repoUrls = parseRepoUrls(repoText)
    const repoError = validateRepoUrlList(repoUrls)
    if (repoError) {
      setFormError(repoError)
      return
    }
    if (!goal.trim()) {
      setFormError('请填写研究目标')
      return
    }

    try {
      const created = await createTask.mutateAsync({
        goal: goal.trim(),
        repo_urls: repoUrls,
        paper_urls: parseRepoUrls(paperText),
        output_language: outputLanguage,
        template: template.trim() || null,
        permissions,
      })
      try {
        await generatePlan.mutateAsync(created.task_id)
        toast.success('任务已创建，计划等待审阅')
      } catch {
        // 任务已创建：跳到计划页继续（计划页会显示生成中或允许重试），不要停在创建页。
        toast.message('任务已创建，计划仍在生成，可在计划页查看')
      }
      navigate(routePaths.tasks.section(created.task_id, 'plan'))
    } catch (error) {
      const message = error instanceof Error ? error.message : '创建任务失败'
      setFormError(message)
      toast.error(message)
    }
  }

  const requestSubmit = () => {
    const form = document.getElementById('task-create-form') as HTMLFormElement | null
    form?.requestSubmit()
  }

  return (
    <div className="mo-page-shell min-w-0 py-6">
      <StatusGuide
        title={guide.title}
        whatNow={guide.whatNow}
        blockReason={formError ?? undefined}
        primaryAction={{
          label: isSubmitting ? '提交中…' : guide.primaryAction,
          onClick: requestSubmit,
          disabled: isSubmitting,
        }}
        ornament="hand-left"
        ornamentLabel={false}
      />

      <div className="mt-6 grid gap-8 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <form
          id="task-create-form"
          onSubmit={submit}
          className="min-w-0 border-t-2 border-blue-700 bg-background/80 py-6"
        >
          <div className="space-y-2">
            <Label htmlFor="research-goal">研究目标</Label>
            <Textarea
              id="research-goal"
              value={goal}
              onChange={(event) => setGoal(event.target.value)}
              rows={5}
              placeholder="描述要比较、验证或设计的研究问题"
              required
            />
            <div className="flex flex-wrap gap-2 pt-1">
              {GOAL_EXAMPLES.map((example, index) => (
                <Button
                  key={example}
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setGoal(example)}
                >
                  <span className="font-mono text-[10px] text-blue-700">0{index + 1}</span>
                  {example}
                </Button>
              ))}
            </div>
          </div>

          <div className="mt-6 grid gap-5 md:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="repo-urls">仓库 URL（可选，每行一个）</Label>
              <Textarea
                id="repo-urls"
                value={repoText}
                onChange={(event) => setRepoText(event.target.value)}
                rows={4}
                placeholder="https://github.com/owner/repo"
              />
              <p className="text-xs text-[var(--mo-ink-muted)]">{guide.repoUrlHelp}</p>
            </div>
            <div className="space-y-2">
              <Label htmlFor="paper-urls">论文或文档 URL（可选，每行一个）</Label>
              <Textarea
                id="paper-urls"
                value={paperText}
                onChange={(event) => setPaperText(event.target.value)}
                rows={4}
              />
            </div>
          </div>

          <Collapsible.Root className="mt-6 border border-[var(--mo-line)] bg-muted/20">
            <Collapsible.Trigger asChild>
              <Button type="button" variant="ghost" className="w-full justify-between px-4">
                高级设置
                <ChevronDown className="h-4 w-4" aria-hidden />
              </Button>
            </Collapsible.Trigger>
            <Collapsible.Content className="border-t border-[var(--mo-line)] p-4">
              <div className="grid gap-4 md:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="report-template">报告模板</Label>
                  <Input
                    id="report-template"
                    value={template}
                    onChange={(event) => setTemplate(event.target.value)}
                    placeholder="默认模板"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="output-language">输出语言</Label>
                  <select
                    id="output-language"
                    className="h-9 w-full border border-input bg-background px-3 text-sm"
                    value={outputLanguage}
                    onChange={(event) => setOutputLanguage(event.target.value as OutputLanguage)}
                  >
                    <option value="zh">中文</option>
                    <option value="en">English</option>
                  </select>
                </div>
              </div>

              <fieldset className="mt-5 border-t border-[var(--mo-line)] pt-4">
                <legend className="text-sm font-medium">权限与资源</legend>
                <p className="mt-1 text-xs text-[var(--mo-ink-muted)]">
                  默认保守；高风险动作在执行前仍由服务端单独审批。
                </p>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  {([
                    ['allow_web_search', '允许联网调研'],
                    ['allow_repo_clone', '允许克隆仓库'],
                    ['allow_smoke_test', '允许冒烟测试'],
                    ['allow_dependency_install', '允许安装依赖'],
                    ['has_gpu', '可使用 GPU'],
                  ] as const).map(([key, label]) => (
                    <label key={key} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={permissions[key]}
                        onChange={() => togglePermission(key)}
                      />
                      {label}
                    </label>
                  ))}
                </div>
                <div className="mt-4 max-w-xs space-y-1.5">
                  <Label htmlFor="max-runtime">最长运行时间（分钟）</Label>
                  <Input
                    id="max-runtime"
                    type="number"
                    min={1}
                    max={1440}
                    value={permissions.max_runtime_minutes}
                    onChange={(event) =>
                      setPermissions((current) => ({
                        ...current,
                        max_runtime_minutes: Number(event.target.value),
                      }))
                    }
                  />
                </div>
              </fieldset>
            </Collapsible.Content>
          </Collapsible.Root>

          {formError && <p className="mt-4 text-sm text-destructive" role="alert">{formError}</p>}
        </form>

        <aside className="border-l border-blue-200 pl-5">
          <p className="font-mono text-xs uppercase text-blue-700">CONTROLLED START</p>
          <h2 className="mt-2 text-lg font-semibold">先计划，再执行</h2>
          <ol className="mt-4 space-y-4 text-sm text-[var(--mo-ink-muted)]">
            <li><strong className="text-[var(--mo-ink)]">01</strong> 定义问题与资料范围</li>
            <li><strong className="text-[var(--mo-ink)]">02</strong> 审阅候选仓库与计划</li>
            <li><strong className="text-[var(--mo-ink)]">03</strong> 批准后才进入执行</li>
          </ol>
          <Button asChild variant="outline" className="mt-6">
            <Link to={routePaths.tasks.list()}>
              <History className="h-4 w-4" aria-hidden />
              返回任务列表
            </Link>
          </Button>
          <div className="mt-6 border-t border-[var(--mo-line)] pt-4 text-xs text-[var(--mo-ink-muted)]">
            <Sparkles className="mb-2 h-4 w-4 text-blue-700" aria-hidden />
            创建只会生成调研计划，不会执行仓库脚本、安装依赖或调用高风险能力。
          </div>
        </aside>
      </div>
    </div>
  )
}
