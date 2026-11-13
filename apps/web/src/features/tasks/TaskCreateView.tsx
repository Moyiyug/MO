import { useState } from 'react'
import * as Collapsible from '@radix-ui/react-collapsible'
import { ArrowLeft, BookOpen, Check, ChevronDown, FolderGit2, ShieldCheck, Sparkles } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { MOError } from '@/api/client'
import { useMetaDefaults } from '@/api/meta'
import { useCreateTask, useGeneratePlan } from '@/api/tasks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { WorkspaceHeader } from '@/components/common/WorkspaceHeader'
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
  const [unknown, setUnknown] = useState(false)
  const isSubmitting = createTask.isPending
  const guide = PAGE_GUIDE_COPY.taskCreate

  const togglePermission = (key: keyof Omit<TaskPermissions, 'max_runtime_minutes'>) => {
    setPermissions((current) => ({ ...current, [key]: !current[key] }))
  }

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (isSubmitting || unknown) return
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
      if (!(error instanceof MOError) || error.status === 0 || error.status >= 500) setUnknown(true)
      else setFormError('任务未创建。请检查目标、来源和高级设置后重试。')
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
    <div className="m3-page m3-fixed-task-create min-w-0">
      <WorkspaceHeader
        className="m3-fixed-task-page-heading"
        title="新建研究任务"
        leading={
          <Link to={routePaths.tasks.list()} className="m3-btn m3-btn--icon" aria-label="返回任务列表">
            <ArrowLeft aria-hidden />
          </Link>
        }
      />

      <div className="m3-fixed-task-create-grid">
        <form
          id="task-create-form"
          onSubmit={submit}
          className="m3-panel m3-create-form"
          aria-label={guide.title}
        >
          <div className="m3-field">
            <label htmlFor="research-goal">研究目标</label>
            <textarea
              id="research-goal"
              value={goal}
              onChange={(event) => setGoal(event.target.value)}
              rows={3}
              maxLength={4000}
              placeholder="写下研究问题，以及你会用什么标准判断结果"
              required
            />
          </div>
          {!goal && (
            <details className="m3-task-goal m3-create-examples">
              <summary>查看目标示例</summary>
              <div className="m3-chips">
                {GOAL_EXAMPLES.map((example) => (
                  <button key={example} type="button" className="m3-chip" onClick={() => setGoal(example)}>
                    {example}
                  </button>
                ))}
              </div>
            </details>
          )}

          <fieldset className="m3-task-modes" aria-label="研究对象" data-testid="research-mode">
            <legend>研究对象</legend>
            {([
              ['repo', '仓库 + 论文', '阅读实现，对照论文或文档', FolderGit2],
              ['paper_only', '仅论文', '整理文献、比较方法与证据', BookOpen],
            ] as const).map(([mode, label, description, Icon]) => (
              <label key={mode} className="m3-task-mode" data-selected={researchMode === mode || undefined}>
                <input
                  className="sr-only"
                  type="radio"
                  name="task-research-mode"
                  aria-label={label}
                  checked={researchMode === mode}
                  onChange={() => setResearchMode(mode)}
                />
                <Icon aria-hidden="true" />
                <span><strong>{label}</strong><small>{description}</small></span>
                <span className="m3-task-mode-mark" aria-hidden="true">{researchMode === mode && <Check />}</span>
              </label>
            ))}
          </fieldset>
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

          {formError && <ActionFeedback state="submit-error" description={formError} />}
          {unknown && <ActionFeedback
            state="unknown"
            description="暂时无法确认任务是否已创建。草稿仍保留在这里，请先在任务列表核对。"
            action={<Link target="_blank" to={routePaths.tasks.list()} className="m3-btn m3-btn--outlined">查看任务列表</Link>}
          />}
          <div className="m3-create-actions">
            <span>先生成计划，审阅并批准后可另行开始执行。</span>
            <button type="submit" className="m3-btn m3-btn--filled" disabled={isSubmitting || unknown}>
              <Sparkles aria-hidden />
              {isSubmitting ? '提交中…' : guide.primaryAction}
            </button>
          </div>
        </form>

        <aside className="m3-task-create-scope" aria-label="当前设置">
          <ShieldCheck aria-hidden="true" />
          <h2>当前设置</h2>
          <dl>
            <dt>报告语言</dt><dd>{outputLanguage === 'zh' ? '中文' : 'English'}</dd>
            <dt>最长运行时间</dt><dd>{permissions.max_runtime_minutes} 分钟</dd>
            <dt>联网搜索</dt><dd>{permissions.allow_web_search ? '允许' : '关闭'}</dd>
            <dt>依赖安装</dt><dd>{permissions.allow_dependency_install ? '需审批' : '关闭'}</dd>
          </dl>
        </aside>
      </div>
    </div>
  )
}
