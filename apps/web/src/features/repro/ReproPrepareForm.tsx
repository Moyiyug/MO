import { AlertTriangle } from 'lucide-react'
import { useRef, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { type ReproSourcePreview, useReproRuns } from '@/api/repro'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'

import { reproHistoryHref } from './reproHistoryNavigation'
import { editReproDraft, useReproPreparation, useReproPreparationActions, useReproPreparationPreview } from './reproPreparation'
import { RootRepair } from './RootRepair'

const examples = ['karpathy/micrograd', 'karpathy/minGPT']

function SourcePreview({ preview, confirmed, locked }: { preview: ReproSourcePreview; confirmed: boolean; locked: boolean }) {
  return (
    <div className="repro-preview">
      <h4>{preview.display_name}</h4>
      <p>{preview.entries.filter((file) => file.type === 'file').length} 个文件 · {(preview.total_bytes / 1024).toFixed(1)} KB</p>
      <p>已排除虚拟环境、缓存、已知密钥和大模型文件{preview.excluded_count != null ? `（${preview.excluded_count} 项）` : ''}。</p>
      {preview.commit ? <p>提交 <code>{preview.commit.slice(0, 12)}</code></p> : null}
      <details>
        <summary>查看将导入的文件</summary>
        <ul>{preview.entries.slice(0, 200).map((entry) => <li key={entry.path}>{entry.path}</li>)}</ul>
        {preview.entries.length > 200 ? <p>仅展示前 200 项。</p> : null}
      </details>
      {confirmed ? <p role="status" className="repro-source-confirmed">已确认此来源</p>
        : <button type="button" className="m3-btn m3-btn--tonal" disabled={locked}
          onClick={() => useReproPreparation.setState({ confirmed: true })}>确认此来源</button>}
    </div>
  )
}

function VerificationFields({ draft }: { draft: ReturnType<typeof useReproPreparation.getState>['draft'] }) {
  return (
    <details className="repro-form-details" open={draft.fixedTarget || undefined}>
      <summary>明确验收标准（可选）</summary>
      <label className="repro-form-check">
        <input type="checkbox" checked={draft.fixedTarget} onChange={(event) => editReproDraft({ fixedTarget: event.target.checked })} />
        固定本次命令与预期输出
      </label>
      <p>验收会与来源文件和命令绑定。</p>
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
            <textarea id="repro-target-args" rows={3} required value={draft.args}
              onChange={(event) => editReproDraft({ args: event.target.value })} />
          </div>
          <div className="m3-field">
            <label htmlFor="repro-target-sources">依据与脚本文件（每行一个仓库内路径）</label>
            <textarea id="repro-target-sources" rows={3} required value={draft.files}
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
  const { draft, phase, confirmed, previewing, sourceId, feedback, createdId } = useReproPreparation()
  const preview = useReproPreparationPreview()
  const actions = useReproPreparationActions()
  const form = useRef<HTMLFormElement>(null)
  const composing = useRef(false)
  const writing = phase === 'creating' || phase === 'importing'
  const unknown = phase === 'unknown'
  const locked = writing || unknown
  const rootReady = root.data?.workspace_root_configured === true
  const rootPath = root.data?.workspace_root?.fallback ? root.data.workspace_root.configured : null

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!rootReady || composing.current) return
    const submittedForm = form.current
    const run = await actions.submit()
    if (run && submittedForm?.isConnected) navigate(routePaths.repro.run(run.id))
  }

  return (
    <form ref={form} className="repro-prepare" onSubmit={(event) => void submit(event)} aria-labelledby="repro-prepare-heading"
      onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }}
      onKeyDown={(event) => {
        if (event.target instanceof HTMLInputElement && event.target.type === 'text'
          && event.key === 'Enter' && !shouldSubmitOnEnter(event, composing.current)) event.preventDefault()
      }}>
      <h2 id="repro-prepare-heading" className="m3-section-title">准备新的复现</h2>
      <section className="repro-form-section" aria-labelledby="repro-source-heading">
        <h3 id="repro-source-heading">选择来源</h3>
        <fieldset className="repro-form-fields" disabled={locked}>
          <div className="m3-chips" role="radiogroup" aria-label="来源类型">
            {([['git', 'Git 仓库'], ['local', '本机目录']] as const).map(([value, label]) => (
              <label key={value} className="m3-chip repro-radio">
                <input type="radio" name="repro-source-kind" checked={draft.sourceKind === value}
                  onChange={() => editReproDraft({ sourceKind: value, source: '' })} />{label}
              </label>
            ))}
          </div>
          <div className="m3-field">
            <label htmlFor="repro-url">{draft.sourceKind === 'git' ? '仓库地址' : '服务主机上的目录'}</label>
            <input id="repro-url" value={draft.source} required maxLength={draft.sourceKind === 'git' ? 2000 : 4000}
              placeholder={draft.sourceKind === 'git' ? 'https://github.com/owner/repo' : 'D:\\研究\\实验仓库'}
              onChange={(event) => editReproDraft({ source: event.target.value })} />
          </div>
          {draft.sourceKind === 'local' ? <p>目录须位于 MO 服务运行的电脑。导入会创建独立副本。</p>
            : <div className="m3-chips">
              {examples.map((example) => <button type="button" key={example} className="m3-chip"
                onClick={() => editReproDraft({ source: `https://github.com/${example}` })}>{example}</button>)}
            </div>}
        </fieldset>
      </section>

      <section className="repro-form-section" aria-labelledby="repro-preview-heading">
        <h3 id="repro-preview-heading">预览并确认来源</h3>
        <p>{draft.sourceKind === 'git' ? '预览会获取仓库以列出可导入的文件。' : '预览会列出可导入的目录文件。'}</p>
        <button type="button" className="m3-btn m3-btn--outlined" disabled={locked || previewing || !draft.source.trim()}
          onClick={() => void actions.preview()}>预览来源</button>
        {previewing ? <ActionFeedback state="loading" description="正在读取来源文件。" /> : null}
        {feedback?.operation === 'preview' ? <ActionFeedback state="read-error" description={feedback.text} /> : null}
        {preview ? <SourcePreview preview={preview} confirmed={confirmed} locked={locked} /> : null}
      </section>

      <section className="repro-form-section" aria-labelledby="repro-goal-heading">
        <h3 id="repro-goal-heading">确定目标与限制</h3>
        <fieldset className="repro-form-fields">
          <div className="m3-chips" role="radiogroup" aria-label="模式">
            {([['reproduce', '验证仓库'], ['diagnose', '只诊断不运行']] as const).map(([value, label]) => (
              <label key={value} className="m3-chip repro-radio">
                <input type="radio" name="repro-mode" checked={draft.mode === value}
                  onChange={() => editReproDraft({ mode: value })} />{label}
              </label>
            ))}
          </div>
          <div className="m3-field">
            <label htmlFor="repro-notes">本次目标（可选）</label>
            <textarea id="repro-notes" rows={3} maxLength={7000} value={draft.goal} placeholder="例如只验证 README 中的数值示例"
              onChange={(event) => editReproDraft({ goal: event.target.value })} />
          </div>
          <VerificationFields draft={draft} />
          <details className="repro-form-details" open={draft.limits || draft.paper ? true : undefined}>
            <summary>资源与环境限制（可选）</summary>
            <div className="repro-form-fields">
              <div className="m3-field">
                <label htmlFor="repro-limits">资源与环境说明</label>
                <textarea id="repro-limits" rows={3} maxLength={2900} value={draft.limits}
                  placeholder="例如只用 CPU，不下载数据。请勿填写密码或密钥。"
                  onChange={(event) => editReproDraft({ limits: event.target.value })} />
              </div>
              <div className="m3-field">
                <label htmlFor="repro-paper">论文（可选）</label>
                <input id="repro-paper" maxLength={2000} value={draft.paper} placeholder="arXiv 链接或编号"
                  onChange={(event) => editReproDraft({ paper: event.target.value })} />
              </div>
            </div>
          </details>
        </fieldset>
      </section>

      <section className="repro-form-section" aria-labelledby="repro-plan-heading">
        <h3 id="repro-plan-heading">生成待审阅计划</h3>
        <p>先生成计划供你审阅。批准后由你另行开始执行，安装依赖和下载资源需要单独许可。</p>
        {!preview || !confirmed ? <p>生成计划前，请先确认来源。</p> : null}
        {root.isLoading ? <ActionFeedback state="loading" description="正在读取工作区配置。" /> : null}
        {root.isError ? <ActionFeedback state={root.data ? 'stale' : 'read-error'} description="暂时无法读取工作区配置。"
          action={<button className="m3-btn m3-btn--outlined" type="button" onClick={() => void root.refetch()}>重试</button>} /> : null}
        {root.data && !rootReady ? <ActionFeedback state="waiting" title="未配置复现工作区"
          description="请在 MO 服务上配置 MO_KERNEL_WORKSPACE_ROOT，再重新读取工作区配置。"
          action={<button className="m3-btn m3-btn--outlined" type="button" onClick={() => void root.refetch()}>重新读取</button>} /> : null}
        {rootPath ? (
          <div className="m3-notice m3-notice--warn repro-root-note" data-testid="repro-root-note">
            <AlertTriangle aria-hidden />
            <div>
              <p>原工作区目录无法满足隔离执行要求，当前使用可用的本机目录。可以查看原目录的权限修复方案。</p>
              <RootRepair key={rootPath} path={rootPath} />
            </div>
          </div>
        ) : null}
        {writing ? <ActionFeedback state="pending" description={phase === 'importing' ? '正在导入已确认的来源。' : '正在生成待审阅计划。'} /> : null}
        {createdId ? <ActionFeedback state="success" title="上次提交的计划已生成" description="最新编辑的草稿已保留。"
          action={<Link className="m3-btn m3-btn--outlined" to={routePaths.repro.run(createdId)}>查看已生成的计划</Link>} /> : null}
        {feedback && feedback.operation !== 'preview' ? <ActionFeedback state="submit-error" description={feedback.text} /> : null}
        {unknown ? <ActionFeedback state="unknown" description="暂时无法确认服务是否创建了复现。草稿已保留，请核对历史记录。"
          action={<button type="button" className="m3-btn m3-btn--outlined"
            onClick={() => navigate(reproHistoryHref(), { state: { reproReconcile: true } })}>核对历史记录</button>} /> : null}
        <button type="submit" className="m3-btn m3-btn--filled" disabled={locked || !preview || !confirmed || !rootReady}
          data-testid="repro-start">{sourceId ? '生成待审阅计划' : '导入并生成计划'}</button>
      </section>
    </form>
  )
}
