import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Compass, FileText, Plus, Search } from 'lucide-react'

import { useCreateProposal, useProposals } from '@/api/proposals'
import { notebookErrorText } from '@/api/notebooks'
import { routePaths } from '@/app/routePaths'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { LoaderBlock } from '@/components/ui/loading'
import { Segmented } from '@/components/ui/segmented'
import { relativeTime } from '@/features/notebook/notebookText'
import type { ProposalDepth, ProposalStage, ProposalSummary } from '@/types/proposal'

const STAGES: ProposalStage[] = ['intake', 'landscape', 'converge', 'vet', 'contract']
const STAGE_ZH = { intake: '起点', landscape: '全景', converge: '收敛', vet: '质询', contract: '契约' } as const
const DEPTH_ZH = { fast: '快速', deep: '深入' } as const

function stageIndex(stage: ProposalStage): number {
  const i = STAGES.indexOf(stage)
  return i < 0 ? 0 : i
}

function progressLabel(p: ProposalSummary): string {
  const step = stageIndex(p.stage) + 1
  const base = `${step}/${STAGES.length} · ${STAGE_ZH[p.stage]}`
  if (p.task_count > 0) return `${base} · ${p.task_count} 任务`
  return base
}

/**
 * 开题 hub — Google Docs / Drive document-library layout.
 * Top bar: +新建 + search. Main: file table (not Keep cards / not notebook grid).
 * Create flows through a dialog, not an always-on hero card wall.
 */
export function ProposalListView() {
  const list = useProposals()
  const create = useCreateProposal()
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [stageFilter, setStageFilter] = useState<'all' | ProposalStage>('all')
  const [creating, setCreating] = useState(false)
  const [seed, setSeed] = useState('')
  const [depth, setDepth] = useState<ProposalDepth>('fast')
  const [error, setError] = useState<string | null>(null)

  const items = useMemo(() => {
    const q = query.trim().toLowerCase()
    let rows = [...(list.data ?? [])]
    if (stageFilter !== 'all') rows = rows.filter((p) => p.stage === stageFilter)
    if (q) {
      rows = rows.filter((p) => {
        const hay = `${p.title} ${p.seed} ${p.direction ?? ''}`.toLowerCase()
        return hay.includes(q)
      })
    }
    rows.sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)))
    return rows
  }, [list.data, query, stageFilter])

  const start = async () => {
    setError(null)
    try {
      const view = await create.mutateAsync({ seed: seed.trim(), depth })
      setCreating(false)
      setSeed('')
      navigate(routePaths.agent.conversation(view.conversation_id))
    } catch (e) {
      setError(notebookErrorText(e, '没能创建开题，请重试。'))
    }
  }

  return (
    <div className="mo-pr-drive">
      <header className="mo-pr-drive-head">
        <div className="mo-pr-drive-title">
          <h1><Compass aria-hidden="true" />开题</h1>
          <p>把模糊想法整理成有依据的研究问题与可执行任务。</p>
        </div>
        <div className="mo-pr-drive-toolbar">
          <Button type="button" onClick={() => { setError(null); setCreating(true) }}>
            <Plus aria-hidden="true" />新建开题
          </Button>
          <label className="mo-pr-drive-search">
            <Search aria-hidden="true" />
            <input
              aria-label="搜索开题"
              placeholder="搜索标题或想法"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <label className="mo-pr-drive-filter">
            <select
              aria-label="按阶段筛选"
              value={stageFilter}
              onChange={(e) => setStageFilter(e.target.value as 'all' | ProposalStage)}
            >
              <option value="all">全部阶段</option>
              {STAGES.map((s) => (
                <option key={s} value={s}>{STAGE_ZH[s]}</option>
              ))}
            </select>
          </label>
        </div>
      </header>

      <section className="mo-pr-drive-table-wrap" aria-label="我的开题">
        {list.isLoading ? <LoaderBlock /> : null}
        {list.isError ? <p role="alert" className="ui-callout ui-callout--danger">开题列表暂时无法加载。</p> : null}
        {!list.isLoading && !list.isError && items.length === 0 ? (
          <div className="mo-pr-drive-empty">
            <FileText aria-hidden="true" />
            <p>{query || stageFilter !== 'all' ? '没有匹配的开题。' : '还没有开题。点击右上角「新建开题」开始。'}</p>
            {!query && stageFilter === 'all' ? (
              <Button type="button" variant="outline" onClick={() => setCreating(true)}>
                <Plus aria-hidden="true" />新建开题
              </Button>
            ) : null}
          </div>
        ) : null}
        {!list.isLoading && items.length > 0 ? (
          <table className="mo-pr-drive-table">
            <thead>
              <tr>
                <th scope="col">标题</th>
                <th scope="col">阶段</th>
                <th scope="col">深度</th>
                <th scope="col">更新</th>
                <th scope="col">进度</th>
              </tr>
            </thead>
            <tbody>
              {items.map((p) => {
                const step = stageIndex(p.stage) + 1
                const pct = Math.round((step / STAGES.length) * 100)
                return (
                  <tr key={p.id}>
                    <td>
                      <button
                        type="button"
                        className="mo-pr-drive-title-btn"
                        onClick={() => navigate(routePaths.agent.conversation(p.conversation_id))}
                      >
                        <FileText aria-hidden="true" />
                        <span>
                          <strong>{p.title || '未命名开题'}</strong>
                          <small>{p.direction ? `方向：${p.direction}` : p.seed || '未填写想法'}</small>
                        </span>
                      </button>
                    </td>
                    <td><span className="mo-pr-tag">{STAGE_ZH[p.stage]}</span></td>
                    <td>{DEPTH_ZH[p.depth]}</td>
                    <td>{relativeTime(p.updated_at)}</td>
                    <td>
                      <div className="mo-pr-drive-progress" title={progressLabel(p)}>
                        <span className="mo-pr-drive-bar-track">
                          <span className="mo-pr-drive-bar" style={{ width: `${pct}%` }} />
                        </span>
                        <em>{progressLabel(p)}</em>
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        ) : null}
      </section>

      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent className="mo-pr-drive-dialog max-w-lg">
          <DialogHeader>
            <DialogTitle>新建开题</DialogTitle>
            <DialogDescription>一句话写下你想研究的事，可以很模糊；之后由导师带你走五步。</DialogDescription>
          </DialogHeader>
          <label className="mo-pr-drive-field" htmlFor="proposal-seed">
            你想研究什么？
            <textarea
              id="proposal-seed"
              rows={3}
              value={seed}
              placeholder="例如：想看看小模型能不能靠检索追上大模型的问答效果"
              onChange={(e) => setSeed(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !create.isPending) {
                  e.preventDefault()
                  void start()
                }
              }}
            />
          </label>
          <div className="mo-pr-drive-field">
            <span>深度档位</span>
            <Segmented
              ariaLabel="深度档位"
              size="sm"
              value={depth}
              onChange={(v) => setDepth(v as ProposalDepth)}
              options={[
                { value: 'fast', label: '快速（约 8 轮）' },
                { value: 'deep', label: '深入（约 16 轮）' },
              ]}
            />
          </div>
          {error ? <p role="alert" className="mo-pr-error">{error}</p> : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setCreating(false)}>取消</Button>
            <Button type="button" disabled={create.isPending} onClick={() => void start()}>
              <Plus aria-hidden="true" />开始开题
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
