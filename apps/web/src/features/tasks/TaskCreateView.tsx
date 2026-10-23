import { useState } from 'react'
import * as Collapsible from '@radix-ui/react-collapsible'
import { ArrowLeft, ChevronDown, Info, ShieldCheck, Sparkles } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { useMetaDefaults } from '@/api/meta'
import { useCreateTask, useGeneratePlan } from '@/api/tasks'
import { PAGE_GUIDE_COPY } from '@/lib/uiCopy'
import { parseRepoUrls, validateRepoUrlList } from '@/lib/repoValidation'
import type { ResearchMode } from '@/types/task'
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
  const [researchMode, setResearchMode] = useState<ResearchMode>('repo')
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
  const isSubmitting = createTask.isPending
  const guide = PAGE_GUIDE_COPY.taskCreate

  const togglePermission = (key: keyof Omit<TaskPermissions, 'max_runtime_minutes'>) => {
    setPermissions((current) => ({ ...current, [key]: !current[key] }))
  }

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setFormError(null)
    const repoUrls = researchMode === 'paper_only' ? [] : parseRepoUrls(repoText)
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
        research_mode: researchMode,
      })
      // 规划要调用模型，可能要二三十秒：不等它，先跳到计划页，那里会轮询到计划出现。
      generatePlan
        .mutateAsync(created.task_id)
        .then(() => toast.success('计划已生成，等待审阅'))
        .catch(() => toast.message('计划生成未成功，可在计划页重试'))
      navigate(routePaths.tasks.section(created.task_id, 'plan'))
    } catch (error) {
      const message = error instanceof Error ? error.message : '创建任务失败'
      setFormError(message)
      toast.error(message)
    }
  }

  const summary = [
    template.trim() ? `报告模板：${template.trim()}` : '报告模板：默认',
    outputLanguage === 'en' ? 'English' : '中文',
    permissions.allow_web_search ? '可联网搜索' : '不联网搜索',
    permissions.allow_repo_clone ? '允许克隆仓库' : '不克隆仓库',
    permissions.allow_dependency_install ? '可安装依赖' : '不安装依赖',
    `最长 ${permissions.max_runtime_minutes} 分钟`,
  ].join(' · ')

  return (
    <div className="m3-page min-w-0">
      <header className="m3-topbar">
        <Link to={routePaths.tasks.list()} className="m3-btn m3-btn--icon" aria-label="返回任务列表">
          <ArrowLeft aria-hidden />
        </Link>
        <h1>新建研究任务</h1>
      </header>

      <div className="m3-page-body m3-grid-2 m3-grid-2--340">
        <form
          id="task-create-form"
          onSubmit={submit}
          className="m3-panel m3-create-form"
          aria-label={guide.title}
        >
          <h2 className="m3-create-title">你想研究什么？</h2>
          <p className="m3-create-lead">写下研究目标，MO 会先找候选仓库和论文、生成计划，等你确认后才开始执行。</p>

          <div className="m3-field">
            <label htmlFor="research-goal">研究目标</label>
            <textarea
              id="research-goal"
              value={goal}
              onChange={(event) => setGoal(event.target.value)}
              rows={4}
              placeholder="描述要比较、验证或设计的研究问题"
              required
            />
          </div>
          <p className="m3-field-help">写清要比较、验证或设计的问题。越具体，候选仓库越准。</p>
          <div className="m3-chips m3-create-examples">
            {GOAL_EXAMPLES.map((example) => (
              <button key={example} type="button" className="m3-chip" onClick={() => setGoal(example)}>
                <Sparkles aria-hidden />
                {example}
              </button>
            ))}
          </div>

          <div className="m3-chips" role="radiogroup" aria-label="研究对象" data-testid="research-mode">
            {([
              ['repo', '仓库 + 论文'],
              ['paper_only', '仅论文'],
            ] as const).map(([mode, label]) => (
              <button
                key={mode}
                type="button"
                role="radio"
                aria-checked={researchMode === mode}
                className={`m3-chip${researchMode === mode ? ' is-selected' : ''}`}
                onClick={() => setResearchMode(mode)}
              >
                {label}
              </button>
            ))}
          </div>
          {researchMode === 'paper_only' && (
            <p className="m3-field-help">仅论文：不找仓库、不克隆，用论文链接或按研究目标检索公开学术索引，报告按文献综述的证据门槛（缺口上限 40%）。</p>
          )}

          <div className="m3-create-two">
            <div hidden={researchMode === 'paper_only'}>
              <div className="m3-field">
                <label htmlFor="repo-urls">仓库链接（可选）</label>
                <textarea
                  id="repo-urls"
                  value={repoText}
                  onChange={(event) => setRepoText(event.target.value)}
                  rows={3}
                  placeholder="https://github.com/owner/repo，每行一个"
                />
              </div>
              <p className="m3-field-help">{guide.repoUrlHelp}</p>
            </div>
            <div>
              <div className="m3-field">
                <label htmlFor="paper-urls">论文或文档链接（可选）</label>
                <textarea
                  id="paper-urls"
                  value={paperText}
                  onChange={(event) => setPaperText(event.target.value)}
                  rows={3}
                  placeholder="arXiv、DOI 或网页链接，每行一个"
                />
              </div>
              <p className="m3-field-help">也可以之后在计划页补充</p>
            </div>
          </div>

          <Collapsible.Root className="m3-create-adv">
            <Collapsible.Trigger asChild>
              <button type="button" className="m3-create-adv-trigger" aria-label="高级设置">
                <ShieldCheck aria-hidden />
                <b>高级设置</b>
                <small>{summary}</small>
                <ChevronDown className="m3-create-adv-chev" aria-hidden />
              </button>
            </Collapsible.Trigger>
            <Collapsible.Content className="m3-create-adv-body">
              <div className="m3-create-two">
                <div className="m3-field" style={{ ['--m3-field-bg' as string]: 'var(--m3-surface-container-low)' }}>
                  <label htmlFor="report-template">报告模板</label>
                  <input
                    id="report-template"
                    value={template}
                    onChange={(event) => setTemplate(event.target.value)}
                    placeholder="默认模板"
                  />
                </div>
                <div className="m3-field" style={{ ['--m3-field-bg' as string]: 'var(--m3-surface-container-low)' }}>
                  <label htmlFor="output-language">输出语言</label>
                  <select
                    id="output-language"
                    value={outputLanguage}
                    onChange={(event) => setOutputLanguage(event.target.value as OutputLanguage)}
                  >
                    <option value="zh">中文</option>
                    <option value="en">English</option>
                  </select>
                </div>
              </div>

              <fieldset className="m3-create-perms">
                <legend>权限与资源</legend>
                <p>默认保守；高风险动作在执行前仍由服务端单独审批。</p>
                <div className="m3-create-perm-grid">
                  {([
                    ['allow_web_search', '允许联网调研'],
                    ['allow_repo_clone', '允许克隆仓库'],
                    ['allow_smoke_test', '允许冒烟测试'],
                    ['allow_dependency_install', '允许安装依赖'],
                    ['has_gpu', '可使用 GPU'],
                  ] as const).map(([key, label]) => (
                    <label key={key} className="m3-check-row">
                      <input
                        type="checkbox"
                        checked={permissions[key]}
                        onChange={() => togglePermission(key)}
                      />
                      {label}
                    </label>
                  ))}
                </div>
                <div className="m3-field m3-create-runtime" style={{ ['--m3-field-bg' as string]: 'var(--m3-surface-container-low)' }}>
                  <label htmlFor="max-runtime">最长运行时间（分钟）</label>
                  <input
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

          {formError && <p className="m3-create-error" role="alert">{formError}</p>}
          <div className="m3-create-actions">
            <Link to={routePaths.tasks.list()} className="m3-btn m3-btn--text">取消</Link>
            <button type="submit" className="m3-btn m3-btn--filled" disabled={isSubmitting}>
              <Sparkles aria-hidden />
              {isSubmitting ? '提交中…' : guide.primaryAction}
            </button>
          </div>
        </form>

        <aside className="m3-panel m3-create-side" aria-label="先计划，再执行">
          <h2 className="m3-side-title">先计划，再执行</h2>
          <ol className="m3-steps">
            <li><span>1</span><div><b>理解目标</b><small>拆出要回答的问题，有歧义时先问你</small></div></li>
            <li><span>2</span><div><b>找候选来源</b><small>搜索 GitHub 和论文库，给出推荐理由</small></div></li>
            <li><span>3</span><div><b>你确认计划</b><small>确认仓库、评分权重和步骤后才执行</small></div></li>
          </ol>
          <div className="m3-note"><Info aria-hidden />创建只会生成调研计划，不会执行仓库脚本、安装依赖或调用高风险能力。</div>
        </aside>
      </div>
    </div>
  )
}
