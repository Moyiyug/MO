import { AlertTriangle, ChevronRight, FlaskConical, Wrench } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { type CreateReproInput, useCreateRepro, useReproRuns } from '@/api/repro'
import { routePaths } from '@/app/routePaths'

import { RootRepair } from './RootRepair'
import { STAGE_ZH, STATUS_ZH, VERDICT_ZH } from './reproView'

function runTone(status: string) {
  if (status === 'done') return 'ok'
  if (status === 'needs_user') return 'wait'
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
  const navigate = useNavigate()
  const [form, setForm] = useState<CreateReproInput>({ repo_url: '', paper_ref: '', notes: '', mode: 'reproduce' })
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    create.mutate(form, { onSuccess: (run) => navigate(routePaths.repro.run(run.id)) })
  }
  const items = runs.data?.items ?? []
  return (
    <div className="repro-page min-w-0" data-testid="repro-home">
      <header className="mo-page-head repro-page-head">
        <div className="min-w-0">
          <h1>复现工作台</h1>
          <p>给一个仓库，MO 在本机隔离环境里把它跑通，并对照论文数字给出结论。</p>
        </div>
      </header>
      <div className="m3-grid-2 m3-grid-2--400">
        <form className="m3-panel m3-create-form repro-create" onSubmit={submit} aria-label="新建复现">
          <h2 className="m3-create-title">复现一个仓库</h2>
          <p className="m3-create-lead">MO 会读 README、探测本机环境、装依赖、跑通最小示例，再对照论文数字；遇到需要你决定的事会停下来问你，结论只凭证据给出。</p>
          <div className="m3-field">
            <label htmlFor="repro-url">仓库地址</label>
            <input id="repro-url" value={form.repo_url} required placeholder="https://github.com/owner/repo"
              onChange={(e) => setForm({ ...form, repo_url: e.target.value })} />
          </div>
          <div className="m3-chips m3-create-examples">
            {EXAMPLES.map((u) => <button key={u} type="button" className="m3-chip" onClick={() => setForm({ ...form, repo_url: u })}>{u.replace('https://github.com/', '')}</button>)}
          </div>
          <div className="m3-field">
            <label htmlFor="repro-paper">论文（可选）</label>
            <input id="repro-paper" value={form.paper_ref ?? ''} placeholder="arXiv 链接或编号" onChange={(e) => setForm({ ...form, paper_ref: e.target.value })} />
          </div>
          <div className="m3-field">
            <label htmlFor="repro-notes">补充说明（可选）</label>
            <textarea id="repro-notes" rows={3} value={form.notes ?? ''} placeholder="例如：想复现表 2 的第一行；实验室服务器 ssh lab@10.0.0.2，数据在 /data"
              onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </div>
          <div className="m3-chips" role="radiogroup" aria-label="模式">
            {([['reproduce', '完整复现'], ['diagnose', '只诊断不运行']] as const).map(([v, l]) => (
              <button key={v} type="button" role="radio" aria-checked={form.mode === v} className={`m3-chip${form.mode === v ? ' is-selected' : ''}`} onClick={() => setForm({ ...form, mode: v })}>{l}</button>
            ))}
          </div>
          {create.error ? <p className="repro-err">{String(create.error)}</p> : null}
          {runs.data && !runs.data.workspace_root_configured ? <p className="repro-err">未配置 MO_KERNEL_WORKSPACE_ROOT，无法创建复现工作区。</p> : null}
          {runs.data?.workspace_root?.note ? (
            <div className="m3-notice m3-notice--warn repro-root-note" data-testid="repro-root-note" role="status">
              <AlertTriangle aria-hidden />
              <div>
                <p>{runs.data.workspace_root.note}</p>
                {runs.data.workspace_root.fallback && runs.data.workspace_root.configured ? <RootRepair path={runs.data.workspace_root.configured} /> : null}
              </div>
            </div>
          ) : null}
          <div className="m3-create-actions">
            <button type="submit" className="m3-btn m3-btn--filled" disabled={create.isPending || !form.repo_url.trim()} data-testid="repro-start">
              <Wrench aria-hidden className="size-4" />开始复现
            </button>
          </div>
        </form>
        <section className="m3-panel repro-recent" aria-label="复现记录">
          <div className="m3-panel-head"><h2>最近的复现</h2>{items.length ? <span className="m3-badge">{items.length}</span> : null}</div>
          {items.length === 0 ? <p className="repro-muted repro-recent-empty">还没有记录。</p> : null}
          <ul className="repro-runlist">
            {items.map((r) => (
              <li key={r.id}>
                <Link to={routePaths.repro.run(r.id)} className="m3-list-item repro-runitem" data-testid="repro-run-link">
                  <span className="m3-lead m3-lead--sm m3-hue-blue" aria-hidden><FlaskConical /></span>
                  <span className="min-w-0 flex-1">
                    <strong className="repro-runitem-title">{r.title}</strong>
                    <span className="repro-muted repro-runitem-meta">{STAGE_ZH[r.stage] ?? r.stage}{r.verdict ? ` · ${VERDICT_ZH[r.verdict] ?? r.verdict}` : ''}</span>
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
