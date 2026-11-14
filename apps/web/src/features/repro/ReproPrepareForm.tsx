import { useMutationState } from '@tanstack/react-query'
import { ArrowRight, Check, ClipboardCheck, FileCode2, Folder, GitBranch, Pencil, ScanSearch, ShieldCheck, SlidersHorizontal, Target, type LucideIcon } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { type ReproSourcePreview, useReproRuns } from '@/api/repro'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'

import { reproHistoryHref } from './reproHistoryNavigation'
import { editReproDraft, useReproPreparation, useReproPreparationActions, useReproPreparationPreview } from './reproPreparation'
import { RootRepair } from './RootRepair'

const examples = ['karpathy/micrograd', 'karpathy/minGPT']

function ChoiceCard({ group, value, label, description, icon: Icon, checked, onChange }: {
  group: string; value: string; label: string; description: string; icon: LucideIcon; checked: boolean; onChange: () => void
}) {
  const descriptionId = `${group}-${value}-description`
  return <label className="repro-choice-card">
    <span className="repro-choice-icon"><Icon size={22} aria-hidden="true" /></span>
    <input type="radio" name={group} value={value} aria-label={label} aria-describedby={descriptionId}
      checked={checked} onChange={onChange} />
    <span className="repro-choice-copy"><strong>{label}</strong><small id={descriptionId}>{description}</small></span>
  </label>
}

function SourcePreview({ preview }: { preview: ReproSourcePreview }) {
  return (
    <div className="repro-preview">
      <div className="repro-object-header"><span className="repro-object-icon"><FileCode2 size={24} aria-hidden="true" /></span>
        <div><span className="repro-object-caption">已预览的来源</span><h4>{preview.display_name}</h4></div>
      </div>
      <dl className="repro-object-properties">
        <div><dt>可导入文件</dt><dd>{preview.entries.filter((file) => file.type === 'file').length} 个文件</dd></div>
        <div><dt>大小</dt><dd>{(preview.total_bytes / 1024).toFixed(1)} KB</dd></div>
        {preview.commit ? <div className="repro-object-commit"><dt>提交版本</dt><dd><code>{preview.commit}</code></dd></div> : null}
      </dl>
      <p>已排除虚拟环境、缓存、已知密钥和大模型文件{preview.excluded_count != null ? `（${preview.excluded_count} 项）` : ''}。</p>
      <details>
        <summary>查看将导入的文件</summary>
        <ul>{preview.entries.map((entry) => <li key={entry.path}>{entry.path}</li>)}</ul>
      </details>

    </div>
  )
}

function VerificationFields({ draft, onInvalidTarget }: {
  draft: ReturnType<typeof useReproPreparation.getState>['draft']
  onInvalidTarget: () => void
}) {
  return (
    <details className="repro-form-details" open={draft.fixedTarget || undefined}
      onInvalid={(event) => {
        event.currentTarget.open = true
        onInvalidTarget()
      }}>
      <summary><ClipboardCheck size={18} aria-hidden="true" /><span>明确验收标准（可选）</span></summary>
      <label className="repro-form-check">
        <input type="checkbox" checked={draft.fixedTarget} onChange={(event) => editReproDraft({ fixedTarget: event.target.checked })} />
        固定本次命令与预期输出
      </label>
      <p>已知验收条件时可自行填写。留空时，MO 会先从 README 和代码寻找可核对的最小示例。</p>
      {draft.fixedTarget ? (
        <div className="repro-form-fields">
          <div className="m3-field">
            <label htmlFor="repro-target-kind">目标类型</label>
            <select id="repro-target-kind" value={draft.targetKind}
              onChange={(event) => editReproDraft({ targetKind: event.target.value as typeof draft.targetKind })}>
              <option value="readme_example">README 示例</option>
              <option value="test_suite">指定测试</option>
            </select>
          </div>
          <div className="m3-field">
            <label htmlFor="repro-target-description">目标说明</label>
            <input id="repro-target-description" required maxLength={2000} value={draft.description}
              onChange={(event) => editReproDraft({ description: event.target.value })} />
          </div>
          <div className="m3-field">
            <label htmlFor="repro-target-args">命令参数（每行一项，第一行为 python）</label>
            <textarea id="repro-target-args" rows={3} required value={draft.args} placeholder={'例如\npython\ndemo.py'}
              onChange={(event) => editReproDraft({ args: event.target.value })} />
          </div>
          <div className="m3-field">
            <label htmlFor="repro-target-sources">依据与脚本文件（每行一个仓库内路径）</label>
            <textarea id="repro-target-sources" rows={3} required value={draft.files} placeholder={'例如\nREADME.md\ndemo.py'}
              onChange={(event) => editReproDraft({ files: event.target.value })} />
          </div>
          <div className="m3-field">
            <label htmlFor="repro-target-regex">必须出现的输出（正则表达式）</label>
            <input id="repro-target-regex" required maxLength={2000} value={draft.stdout} placeholder="例如 3 passed"
              onChange={(event) => editReproDraft({ stdout: event.target.value })} />
          </div>
        </div>
      ) : null}
    </details>
  )
}

export function ReproPrepareForm() {
  const navigate = useNavigate()
  const root = useReproRuns()
  const { draft, phase, confirmed, previewing, sourceId, feedback, createdId, step } = useReproPreparation()
  const preview = useReproPreparationPreview()
  const actions = useReproPreparationActions()
  const form = useRef<HTMLFormElement>(null)
  const composing = useRef(false)
  const [targetValidationFailed, setTargetValidationFailed] = useState(false)
  const writing = phase === 'creating' || phase === 'importing'
  const unknown = phase === 'unknown'
  const locked = writing || unknown
  const rootReady = root.data?.workspace_root_configured === true
  const workspace = root.data?.workspace_root
  const rootPath = workspace?.configured
  const repaired = useMutationState({ filters: { mutationKey: ['repro', 'root-repair', rootPath], exact: true },
    select: (mutation) => Boolean((mutation.state.variables as { confirm?: boolean } | undefined)?.confirm),
  }).some(Boolean)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (step !== 3 || !rootReady || composing.current) return
    if (draft.fixedTarget && [draft.description, draft.args, draft.files, draft.stdout].some((value) => !value.trim())) {
      setTargetValidationFailed(true)
      return
    }
    const submittedForm = form.current
    const run = await actions.submit()
    if (run && submittedForm?.isConnected) navigate(routePaths.repro.run(run.id))
  }
  const summary = <>
    <div className="repro-summary-item"><div className="repro-summary-property"><span>{draft.sourceKind === 'git' ? <GitBranch size={16} aria-hidden="true" /> : <Folder size={16} aria-hidden="true" />}来源</span>
      <button type="button" aria-label="编辑来源" disabled={locked || step === 1} onClick={() => useReproPreparation.setState({ step: 1 })}>
        <Pencil size={14} aria-hidden="true" /><span>编辑</span>
      </button></div>
      <strong>{preview?.display_name || draft.source || '先选择一个仓库或目录'}</strong>
      {preview ? <small className="repro-summary-status">{confirmed ? <Check size={14} aria-hidden="true" /> : <FileCode2 size={14} aria-hidden="true" />}{confirmed ? '已确认文件清单' : '文件清单待确认'}</small> : null}
    </div>
    <div className="repro-summary-item"><div className="repro-summary-property"><span><Target size={16} aria-hidden="true" />目标与模式</span>
      <button type="button" aria-label="编辑目标与模式" disabled={locked || !confirmed || step === 3} onClick={() => useReproPreparation.setState({ step: 3 })}>
        <Pencil size={14} aria-hidden="true" /><span>编辑</span>
      </button></div><p>{draft.goal
      ? draft.goal.length > 180 ? `${draft.goal.slice(0, 180)}…` : draft.goal
      : confirmed ? '可补充目标，再生成待审阅计划。' : '确认来源后再确定目标。'}</p></div>
    <p className="repro-summary-mode">{draft.mode === 'diagnose' ? <ScanSearch size={16} aria-hidden="true" /> : <ClipboardCheck size={16} aria-hidden="true" />}{draft.mode === 'diagnose' ? '只诊断不运行' : '验证仓库'}</p>
    <div className="repro-summary-boundary"><ShieldCheck aria-hidden="true" size={20} />
      <p>计划生成后由你审阅。批准计划后，仍需另行开始执行。</p>
    </div>
  </>
  return <div className="repro-preparation">
    {root.isLoading ? <ActionFeedback state="loading" description="正在读取工作区配置。" /> : null}
    {root.isError ? <ActionFeedback state={root.data ? 'stale' : 'read-error'} description="暂时无法读取工作区配置。"
      action={<button className="m3-btn m3-btn--text" type="button" onClick={() => void root.refetch()}>重新读取工作区配置</button>} /> : null}
    {root.data && !rootReady ? <div className="repro-config-note">
      <ActionFeedback state="waiting" title="需要配置复现工作区" description="请先由服务管理员设置可用目录，再继续准备复现。"
        action={<button className="m3-btn m3-btn--text" type="button" onClick={() => void root.refetch()}>重新读取工作区配置</button>} />
      <details><summary>查看配置说明</summary><p>在 MO 服务上配置 MO_KERNEL_WORKSPACE_ROOT 后，重新读取工作区配置。</p></details>
    </div> : null}
    {rootReady && workspace?.note && !workspace.fallback ? <ActionFeedback state="waiting"
      title="工作区权限需要检查" description="MO 无法验证工作区的隔离权限，执行命令会受阻。请联系服务管理员检查目录权限。" /> : null}
    {rootPath && (workspace?.fallback || repaired) ? <details className="repro-config-note" data-testid="repro-root-note">
      <summary>工作区设置</summary>
      <p>{workspace?.fallback ? 'MO 已自动使用备用工作区，可以继续复现。' : '当前工作区已使用原目录。'}</p>
      <RootRepair key={rootPath} path={rootPath} />
    </details> : null}
    {createdId ? <ActionFeedback state="success" title="上次提交的计划已生成"
      action={<Link className="m3-btn m3-btn--outlined" to={routePaths.repro.run(createdId)}>查看已生成的计划</Link>} /> : null}
    {feedback && feedback.operation !== 'preview' ? <ActionFeedback state="submit-error" description={feedback.text} /> : null}
          {writing ? <ActionFeedback state="pending" description={phase === 'importing' ? '正在导入已确认的来源。' : '正在生成待审阅计划。'} /> : null}
          {unknown ? <ActionFeedback state="unknown" description="暂时无法确认服务是否创建了复现。草稿已保留，请核对历史记录。"
            action={<button type="button" className="m3-btn m3-btn--outlined"
              onClick={() => navigate(reproHistoryHref(), { state: { reproReconcile: true } })}>核对历史记录</button>} /> : null}
    <nav aria-label="复现准备步骤" className="repro-steps" data-step={step}>
      <span className="repro-step-track" aria-hidden="true"><span /></span>
      {(['选择来源', '确认文件', '目标与限制'] as const).map((label, index) => {
        const value = (index + 1) as 1 | 2 | 3
        const complete = value === 1 ? Boolean(preview) : value === 2 ? confirmed : false
        return <button key={label} type="button" aria-label={label} aria-current={step === value ? 'step' : undefined} data-complete={complete}
          disabled={value === 2 ? !preview : value === 3 ? !confirmed : false}
          onClick={() => useReproPreparation.setState({ step: value })}>
          <span className="repro-step-number" aria-hidden="true">{complete ? <Check size={16} /> : value}</span><span>{label}</span>
        </button>
      })}
    </nav>
    <div className="repro-preparation-layout">
      <form ref={form} className="repro-prepare" onSubmit={(event) => void submit(event)} aria-labelledby="repro-prepare-heading"
        onChange={() => setTargetValidationFailed(false)}
        onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }}
        onKeyDown={(event) => {
          if (event.target instanceof HTMLInputElement && event.target.type === 'text'
            && event.key === 'Enter' && !shouldSubmitOnEnter(event, composing.current)) event.preventDefault()
        }}>
        {step === 1 ? <section className="repro-form-section repro-step-panel" aria-labelledby="repro-prepare-heading">
          <div className="repro-step-heading"><span>来源</span><h2 id="repro-prepare-heading">从哪里开始？</h2><p>选择代码来源，先查看将导入的文件。</p></div>
          <fieldset className="repro-form-fields" disabled={locked}>
            <div className="repro-source-options" role="radiogroup" aria-label="来源类型">
              {([['git', 'Git 仓库', '从仓库地址获取代码', GitBranch], ['local', '本机目录', '导入服务主机上的代码目录', Folder]] as const).map(([value, label, description, Icon]) => (
                <ChoiceCard key={value} group="repro-source-kind" value={value} label={label} description={description} icon={Icon}
                  checked={draft.sourceKind === value} onChange={() => editReproDraft({ sourceKind: value, source: '' })} />
              ))}
            </div>
            <div className="m3-field">
              <label htmlFor="repro-url">{draft.sourceKind === 'git' ? '仓库地址' : '服务主机上的目录'}</label>
              <input id="repro-url" value={draft.source} required maxLength={draft.sourceKind === 'git' ? 2000 : 4000}
                placeholder={draft.sourceKind === 'git' ? 'https://github.com/owner/repo' : 'D:\\研究\\实验仓库'}
                onChange={(event) => editReproDraft({ source: event.target.value })} />
            </div>
            {draft.sourceKind === 'local' ? <p>目录须位于 MO 服务运行的电脑。导入会创建独立副本。</p>
              : <div className="repro-source-examples"><span>试试</span>{examples.map((example) => <button type="button" key={example}
                onClick={() => editReproDraft({ source: `https://github.com/${example}` })}>{example}</button>)}</div>}
          </fieldset>
          {previewing ? <ActionFeedback state="loading" description="正在读取来源文件。" /> : null}
          {feedback?.operation === 'preview' ? <ActionFeedback state="read-error" description={feedback.text} /> : null}
          <div className="repro-step-footer">
            <p>{draft.sourceKind === 'git' ? '预览会获取仓库并列出文件。' : '预览会列出可导入的目录文件。'}</p>
            <button type="button" className="m3-btn m3-btn--filled" disabled={locked || previewing || !draft.source.trim()}
              onClick={() => void actions.preview()}>预览来源<ArrowRight size={16} aria-hidden="true" /></button>
          </div>
        </section> : null}
        {step === 2 && preview ? <section className="repro-form-section repro-step-panel" aria-labelledby="repro-prepare-heading">
          <div className="repro-step-heading"><span>文件清单</span><h2 id="repro-prepare-heading">确认你的研究来源</h2><p>确认后再填写目标；此时还不会导入或执行代码。</p></div>
          <SourcePreview preview={preview} />
          <div className="repro-step-footer">
            <p className="repro-action-context">已预览 · 等待你确认文件</p>
            <button type="button" className="m3-btn m3-btn--text" onClick={() => useReproPreparation.setState({ step: 1 })}>修改来源</button>
            <button type="button" className="m3-btn m3-btn--filled" disabled={locked}
              onClick={() => useReproPreparation.setState({ confirmed: true, step: 3 })}>确认此来源<ArrowRight size={16} aria-hidden="true" /></button>
          </div>
        </section> : null}
        {step === 3 ? <section className="repro-form-section repro-step-panel" aria-labelledby="repro-prepare-heading">
          <div className="repro-step-heading"><span>目标与限制</span><h2 id="repro-prepare-heading">这次想验证什么？</h2><p>可以写下想了解的问题，也可以留空，先审阅 MO 给出的验证方案。</p></div>
          <fieldset className="repro-form-fields">
            <div className="m3-field">
              <label htmlFor="repro-notes">本次目标（可选）</label>
              <textarea id="repro-notes" rows={3} maxLength={7000} value={draft.goal} placeholder="例如只验证 README 中的数值示例"
                onChange={(event) => editReproDraft({ goal: event.target.value })} />
            </div>
            <div className="repro-mode-options" role="radiogroup" aria-label="模式">
              {([['reproduce', '验证仓库', '审阅计划后，按目标验证代码', ClipboardCheck], ['diagnose', '只诊断不运行', '先分析环境与潜在阻断', ScanSearch]] as const).map(([value, label, description, Icon]) => (
                <ChoiceCard key={value} group="repro-mode" value={value} label={label} description={description} icon={Icon}
                  checked={draft.mode === value} onChange={() => editReproDraft({ mode: value })} />
              ))}
            </div>
            <VerificationFields draft={draft} onInvalidTarget={() => setTargetValidationFailed(true)} />
            {draft.mode === 'reproduce' && draft.fixedTarget ? <div className="repro-approval-options" role="radiogroup"
              aria-labelledby="repro-approval-mode-label" aria-describedby="repro-approval-mode-help">
              <span id="repro-approval-mode-label">命令审批方式</span>
              <div className="repro-approval-choices">
                <label className="repro-form-check">
                  <input type="radio" name="repro-approval-mode" checked={draft.approvalMode === 'review_each'}
                    onChange={() => editReproDraft({ approvalMode: 'review_each' })} />
                  逐项确认
                </label>
                <label className="repro-form-check">
                  <input type="radio" name="repro-approval-mode" checked={draft.approvalMode === 'reviewed_plan'}
                    onChange={() => editReproDraft({ approvalMode: 'reviewed_plan' })} />
                  随计划批准固定命令
                </label>
              </div>
              <p id="repro-approval-mode-help">这条固定命令可随计划一次性批准。你仍需点击开始执行，额外操作需要单独确认。</p>
            </div> : null}
            <details className="repro-form-details" open={draft.limits || draft.paper ? true : undefined}>
              <summary><SlidersHorizontal size={18} aria-hidden="true" /><span>资源与环境要求（可选）</span></summary>
              <div className="repro-form-fields">
                <div className="m3-field">
                  <label htmlFor="repro-limits">给计划的资源与环境要求</label>
                  <textarea id="repro-limits" rows={3} maxLength={2900} value={draft.limits}
                    placeholder="例如只用 CPU，不下载数据。请勿填写密码或密钥。"
                    onChange={(event) => editReproDraft({ limits: event.target.value })} />
                </div>
                <p>这些说明会交给计划；具体执行限制请在待审阅计划中核对。</p>
                <div className="m3-field"><label htmlFor="repro-paper">论文（可选）</label>
                  <input id="repro-paper" maxLength={2000} value={draft.paper} placeholder="arXiv 链接或编号"
                    onChange={(event) => editReproDraft({ paper: event.target.value })} />
                </div>
              </div>
            </details>
          </fieldset>
          <p className="repro-approval-note">批准计划与开始执行是两个独立操作。安装依赖和下载资源需要单独许可。</p>
          {targetValidationFailed && draft.fixedTarget ? <ActionFeedback state="submit-error" title="固定验收信息未填完"
            description="请填写目标说明、命令参数、依据文件和预期输出，或取消固定验收后先生成计划。" /> : null}
          <div className="repro-step-footer">
            <p className="repro-action-context">{unknown ? '结果待核对 · 不会重复提交' : writing ? '正在提交 · 可保留当前草稿' : '来源已确认 · 下一步审阅计划'}</p>
            <button type="button" className="m3-btn m3-btn--text" onClick={() => useReproPreparation.setState({ step: 2 })}>返回确认文件</button>
            <button type="submit" className="m3-btn m3-btn--filled" disabled={locked || !preview || !confirmed || !rootReady}
              data-testid="repro-start">{sourceId ? '生成待审阅计划' : '导入并生成计划'}<ArrowRight size={16} aria-hidden="true" /></button>
          </div>
        </section> : null}
      </form>
      <aside className="repro-summary" aria-label="本次复现摘要"><div className="repro-summary-header"><span className="repro-object-icon"><FileCode2 size={22} aria-hidden="true" /></span><div><span className="repro-object-caption">准备中的尝试</span><h2>本次复现</h2></div></div>{summary}</aside>
      <details className="repro-summary-compact"><summary>查看本次复现摘要</summary>{summary}</details>
    </div>
  </div>
}
