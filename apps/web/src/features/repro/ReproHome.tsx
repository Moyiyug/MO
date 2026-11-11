import { AlertTriangle, ChevronRight, FlaskConical, Wrench } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { type CreateReproInput, useCreateRepro, useImportReproSource, usePreviewReproSource, useReproRuns } from '@/api/repro'
import { routePaths } from '@/app/routePaths'

import { RootRepair } from './RootRepair'
import { STAGE_ZH, STATUS_ZH, VERDICT_ZH } from './reproView'

function runTone(status: string) {
  if (status === 'done') return 'ok'
  if (['needs_user', 'awaiting_approval', 'approved'].includes(status)) return 'wait'
  if (status === 'failed' || status === 'blocked') return 'bad'
  if (['pending', 'preparing', 'running'].includes(status)) return 'run'
  return 'draft'
}

const EXAMPLES = [
  'https://github.com/karpathy/micrograd',
  'https://github.com/karpathy/minGPT',
]

export function ReproHome() {
  const runs = useReproRuns()
  const create = useCreateRepro()
  const preview = usePreviewReproSource()
  const importSource = useImportReproSource()
  const navigate = useNavigate()
  const [form, setForm] = useState<CreateReproInput>({ paper_ref: '', notes: '', mode: 'reproduce' })
  const [sourceKind, setSourceKind] = useState<'git' | 'local'>('git')
  const [source, setSource] = useState('')
  const [targetEnabled, setTargetEnabled] = useState(false)
  const [targetKind, setTargetKind] = useState<'readme_example' | 'test_suite'>('readme_example')
  const [targetDescription, setTargetDescription] = useState('')
  const [targetArgs, setTargetArgs] = useState('python\nexample.py')
  const [targetSources, setTargetSources] = useState('README.md\nexample.py')
  const [targetRegex, setTargetRegex] = useState('')
  const busy = preview.isPending || importSource.isPending || create.isPending
  const changeSource = (value: string) => { setSource(value); preview.reset() }
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!preview.data || busy) return
    try {
      const imported = await importSource.mutateAsync({ preview_id: preview.data.preview_id, manifest_hash: preview.data.manifest_hash })
      const files = targetSources.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
      const run = await create.mutateAsync({ ...form, source_id: imported.source_id,
        ...(targetEnabled ? { verification_target: {
          kind: targetKind, description: targetDescription.trim(), argv: targetArgs.split(/\r?\n/).filter((s) => s.length > 0),
          source_files: files, source_ref: files[0], stdout_regex: targetRegex,
        } } : {}),
      })
      navigate(routePaths.repro.run(run.id))
    } catch { /* mutation error is displayed below */ }
  }
  const items = runs.data?.items ?? []
  return (
    <div className="repro-page min-w-0" data-testid="repro-home">
      <header className="mo-page-head repro-page-head">
        <div className="min-w-0">
          <h1>复现工作台</h1>
          <p>导入仓库，审阅计划，在本机隔离环境中验证示例，并追溯每条结果的运行证据。</p>
        </div>
      </header>
      <div className="m3-grid-2 m3-grid-2--400">
        <form className="m3-panel m3-create-form repro-create" onSubmit={submit} aria-label="新建复现">
          <h2 className="m3-create-title">复现一个仓库</h2>
          <p className="m3-create-lead">先预览来源并生成计划；批准后由你开始执行。安装依赖和下载资源需要单独许可。</p>
          <div className="m3-chips" role="radiogroup" aria-label="来源类型">
            {([['git', 'Git 仓库'], ['local', '本机目录']] as const).map(([value, label]) => (
              <button key={value} type="button" role="radio" aria-checked={sourceKind === value} disabled={busy}
                className={`m3-chip${sourceKind === value ? ' is-selected' : ''}`}
                onClick={() => { setSourceKind(value); changeSource('') }}>{label}</button>
            ))}
          </div>
          <div className="m3-field">
            <label htmlFor="repro-url">{sourceKind === 'git' ? '仓库地址' : '服务主机上的目录'}</label>
            <input id="repro-url" value={source} required disabled={busy}
              placeholder={sourceKind === 'git' ? 'https://github.com/owner/repo' : 'D:\\研究\\实验仓库'}
              onChange={(e) => changeSource(e.target.value)} />
            {sourceKind === 'local' ? <p className="repro-muted">目录须位于 MO 服务运行的电脑。导入会创建独立副本，原目录保持不变。</p> : null}
          </div>
          {sourceKind === 'git' ? <div className="m3-chips m3-create-examples">
            {EXAMPLES.map((u) => <button key={u} type="button" className="m3-chip" disabled={busy} onClick={() => changeSource(u)}>{u.replace('https://github.com/', '')}</button>)}
          </div> : null}
          <button type="button" className="m3-btn m3-btn--outlined" disabled={busy || !source.trim()}
            onClick={() => preview.mutate(sourceKind === 'local' ? { path: source.trim() } : { repo_url: source.trim() })}>
            {preview.isPending ? '正在预览…' : '预览来源'}
          </button>
          {preview.data ? <section className="rounded-xl bg-m3-surface-container p-4 space-y-2" aria-label="导入预览">
            <h3 className="font-semibold">{preview.data.display_name}</h3>
            <p>{preview.data.entries.filter((f) => f.type === 'file').length} 个文件 · {(preview.data.total_bytes / 1024).toFixed(1)} KB</p>
            <p className="repro-muted">已排除虚拟环境、缓存、已知密钥和大模型文件{preview.data.excluded_count != null ? `（${preview.data.excluded_count} 项）` : ''}。</p>
            {preview.data.commit ? <p className="repro-muted">提交：<code>{preview.data.commit.slice(0, 12)}</code></p> : null}
            <details><summary className="cursor-pointer">查看将导入的文件</summary>
              <ul className="max-h-48 overflow-auto text-sm break-all">{preview.data.entries.slice(0, 200).map((f) => <li key={f.path}>{f.path}</li>)}</ul>
              {preview.data.entries.length > 200 ? <p className="repro-muted">仅展示前 200 项。</p> : null}
            </details>
          </section> : null}
          <div className="m3-field">
            <label htmlFor="repro-paper">论文（可选）</label>
            <input id="repro-paper" value={form.paper_ref ?? ''} placeholder="arXiv 链接或编号" onChange={(e) => setForm({ ...form, paper_ref: e.target.value })} />
          </div>
          <div className="m3-field">
            <label htmlFor="repro-notes">本次目标与资源说明（可选）</label>
            <textarea id="repro-notes" rows={3} value={form.notes ?? ''} placeholder="例如：只验证 README 数值示例；使用 CPU，不下载数据。请勿填写密码或密钥。"
              onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </div>
          <div className="m3-chips" role="radiogroup" aria-label="模式">
            {([['reproduce', '验证仓库'], ['diagnose', '只诊断不运行']] as const).map(([v, l]) => (
              <button key={v} type="button" role="radio" aria-checked={form.mode === v} className={`m3-chip${form.mode === v ? ' is-selected' : ''}`} onClick={() => setForm({ ...form, mode: v })}>{l}</button>
            ))}
          </div>
          <details className="space-y-3">
            <summary className="cursor-pointer">明确验收标准（可选）</summary>
            <label className="flex gap-2 items-center"><input type="checkbox" checked={targetEnabled} onChange={(e) => setTargetEnabled(e.target.checked)} />固定本次命令与预期输出</label>
            <p className="repro-muted">有明确标准时，结果会与来源文件和命令绑定；否则先做探索性验证。</p>
            {targetEnabled ? <div className="space-y-3">
              <div className="m3-field"><label htmlFor="repro-target-kind">目标类型</label>
                <select id="repro-target-kind" value={targetKind} onChange={(e) => setTargetKind(e.target.value as typeof targetKind)}>
                  <option value="readme_example">README 示例</option><option value="test_suite">指定测试</option>
                </select></div>
              <div className="m3-field"><label htmlFor="repro-target-description">目标说明</label><input id="repro-target-description" required value={targetDescription} onChange={(e) => setTargetDescription(e.target.value)} /></div>
              <div className="m3-field"><label htmlFor="repro-target-args">命令参数（每行一项，第一行为 python）</label><textarea id="repro-target-args" rows={3} required value={targetArgs} onChange={(e) => setTargetArgs(e.target.value)} /></div>
              <div className="m3-field"><label htmlFor="repro-target-sources">依据与脚本文件（每行一个仓库内路径）</label><textarea id="repro-target-sources" rows={3} required value={targetSources} onChange={(e) => setTargetSources(e.target.value)} /></div>
              <div className="m3-field"><label htmlFor="repro-target-regex">必须出现的输出（正则表达式）</label><input id="repro-target-regex" required value={targetRegex} onChange={(e) => setTargetRegex(e.target.value)} placeholder="例如：3 passed" /></div>
            </div> : null}
          </details>
          {preview.error || importSource.error || create.error ? <p role="alert" className="repro-err">{(preview.error ?? importSource.error ?? create.error)?.message || '操作未完成，请核对来源后重试。'}</p> : null}
          {runs.data && !runs.data.workspace_root_configured ? <p className="repro-err">未配置 MO_KERNEL_WORKSPACE_ROOT，无法创建复现工作区。</p> : null}
          {runs.data?.workspace_root?.note ? (
            <div className="m3-notice m3-notice--warn repro-root-note" data-testid="repro-root-note" role="status">
              <AlertTriangle aria-hidden />
              <div>
                <p>配置的工作区无法满足隔离执行要求，已使用可用的本机工作区。隔离保持开启；如需使用原目录，可查看修复方案。</p>
                {runs.data.workspace_root.fallback && runs.data.workspace_root.configured ? <RootRepair path={runs.data.workspace_root.configured} /> : null}
              </div>
            </div>
          ) : null}
          <div className="m3-create-actions">
            <button type="submit" className="m3-btn m3-btn--filled" disabled={busy || !preview.data || runs.data?.workspace_root_configured === false} data-testid="repro-start">
              <Wrench aria-hidden className="size-4" />{importSource.isPending || create.isPending ? '正在准备计划…' : '导入并生成计划'}
            </button>
          </div>
        </form>
        <section className="m3-panel repro-recent" aria-label="复现记录">
          <div className="m3-panel-head"><h2>最近的复现</h2>{items.length ? <span className="m3-badge">{items.length}</span> : null}</div>
          {runs.isLoading ? <p className="repro-muted">正在读取记录…</p> : null}
          {runs.error ? <p role="alert" className="repro-err">暂时无法读取历史记录，请稍后重试。</p> : null}
          {items.length === 0 ? <p className="repro-muted repro-recent-empty">还没有记录。</p> : null}
          <ul className="repro-runlist">
            {items.map((r) => (
              <li key={r.id}>
                <Link to={routePaths.repro.run(r.id)} className="m3-list-item repro-runitem" data-testid="repro-run-link">
                  <span className="m3-lead m3-lead--sm m3-hue-blue" aria-hidden><FlaskConical /></span>
                  <span className="min-w-0 flex-1">
                    <strong className="repro-runitem-title">{r.title}</strong>
                    <span className="repro-muted repro-runitem-meta">{STAGE_ZH[r.stage] ?? r.stage}{r.verification?.target_verified
                      ? ` · ${r.verification.kind === 'test_suite' ? '目标测试已验证' : '示例已验证'}`
                      : r.verdict ? ` · ${VERDICT_ZH[r.verdict] ?? r.verdict}` : ''}</span>
                  </span>
                  <span className={`m3-badge m3-badge--${runTone(r.status)}`}>{STATUS_ZH[r.status] ?? r.status}</span>
                  <ChevronRight aria-hidden className="repro-runitem-chev" />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  )
}
