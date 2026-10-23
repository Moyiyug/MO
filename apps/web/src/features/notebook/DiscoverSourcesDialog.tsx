import { BookOpenText, Check as CheckIcon, FolderGit2, LoaderCircle, Sparkles } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { notebookErrorText, useBatchAddSources, useDiscoverRun, useStartDiscover } from '@/api/notebooks'
import { Button } from '@/components/ui/button'
import { Check } from '@/components/ui/check'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { routePaths } from '@/app/routePaths'
import { useAgentUiStore } from '@/stores/agentUiStore'
import type { DiscoverItem } from '@/types/notebook'

import { summarizeFailures } from './discoverFailures'

const ROLE_LABEL: Record<string, string> = {
  original: '原始论文',
  survey: '综述',
  benchmark: '基准',
  improvement: '改进',
  related: '相关',
}

function authorLine(item: DiscoverItem): string {
  const first = item.authors?.[0]?.split(/\s+/).slice(-1)[0]
  const who = first ? `${first}${(item.authors?.length ?? 0) > 1 ? ' 等' : ''}` : ''
  return [who, item.year ? String(item.year) : '', item.venue ?? ''].filter(Boolean).join(' · ')
}

/**
 * Discover sources (PLAN §4): goal -> candidate repos and papers. Results stay in this dialog
 * (never in the chat prefix); the user ticks several and adds them in one batch.
 */
export function DiscoverSourcesDialog({ notebookId }: { notebookId: string }) {
  const state = useAgentUiStore((store) => store.discover)
  const close = useAgentUiStore((store) => store.closeDiscover)
  const open = Boolean(state && state.notebookId === notebookId)
  const run = useDiscoverRun(notebookId, open)
  const start = useStartDiscover()
  const batch = useBatchAddSources()
  const [draft, setGoal] = useState<string | null>(null)
  const [picked, setPicked] = useState<Record<string, DiscoverItem>>({})
  const data = run.data ?? null
  const running = data?.status === 'running' || start.isPending
  const goal = draft ?? state?.goal ?? data?.goal ?? ''
  const dismiss = () => {
    setPicked({})
    setGoal(null)
    close()
  }

  const items = useMemo(() => [...(data?.papers ?? []), ...(data?.repos ?? [])], [data])
  const pickedList = Object.values(picked)

  const submit = (event?: React.FormEvent) => {
    event?.preventDefault()
    const text = goal.trim()
    if (text.length < 2) return
    setPicked({})
    start.mutate({ notebookId, goal: text, kinds: ['paper', 'repo'] })
  }

  const [netFail, setNetFail] = useState(false)
  const addPicked = () => {
    setNetFail(false)
    batch.mutate(
      { notebookId, items: pickedList.map((item) => ({ kind: item.kind, ref: item.add_ref })) },
      {
        onSuccess: (res) => {
          const failed = res.results.filter((r) => !r.ok)
          if (failed.length === 0) {
            toast.success(`已加入 ${res.added} 个来源`)
            dismiss()
          } else {
            toast.error(summarizeFailures(res.added, failed, pickedList))
            setNetFail(failed.some((f) => isNetworkFailure(f.error)))
            setPicked((prev) => Object.fromEntries(Object.entries(prev).filter(([, it]) => failed.some((f) => f.ref === it.add_ref))))
          }
          void run.refetch()
        },
      },
    )
  }

  const toggle = (item: DiscoverItem) =>
    setPicked((prev) => {
      const next = { ...prev }
      if (next[item.key]) delete next[item.key]
      else next[item.key] = item
      return next
    })

  return (
    <Dialog open={open} onOpenChange={(next) => (!next ? dismiss() : undefined)}>
      <DialogContent className="mo-nb-dialog mo-discover max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="size-4 text-[var(--mo-cobalt)]" aria-hidden="true" />
            发现来源
          </DialogTitle>
          <DialogDescription>说出你想学什么，MO 会推荐相关论文和代码仓库。勾选后一次加入，不会写进对话。</DialogDescription>
        </DialogHeader>
        <form className="flex gap-2" onSubmit={submit}>
          <Input
            autoFocus
            aria-label="学习目标"
            placeholder="例如：搞懂 HNSW 向量检索的原理和工程实现"
            value={goal}
            maxLength={300}
            onChange={(e) => setGoal(e.target.value)}
            disabled={running}
          />
          <Button type="submit" disabled={goal.trim().length < 2 || running}>
            {running ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Sparkles aria-hidden="true" />}
            {running ? '正在发现…' : data ? '重新发现' : '发现'}
          </Button>
        </form>
        {start.error ? <p role="alert" className="text-sm text-[var(--mo-danger)]">{notebookErrorText(start.error, '发现失败，请稍后重试。')}</p> : null}
        <div className="mo-discover-body" aria-live="polite" aria-busy={running}>
          {running ? (
            <ul className="mo-discover-list" aria-label="正在发现">
              {[0, 1, 2, 3].map((i) => (
                <li key={i} className="mo-discover-skeleton" style={{ animationDelay: `${i * 60}ms` }} />
              ))}
              <li className="mo-nb-muted text-xs">正在检索论文库（arXiv / OpenAlex / Semantic Scholar / Crossref）和 GitHub，通常 10–30 秒。</li>
            </ul>
          ) : null}
          {!running && data && data.status !== 'running' ? (
            <>
              {(data.notes ?? []).map((note) => (
                <p key={note} className="mo-discover-note">{note}</p>
              ))}
              {items.length === 0 ? <p className="mo-nb-muted px-1 py-6 text-center text-sm">没有找到合适的来源，换个说法再试试。</p> : null}
              {(['paper', 'repo'] as const).map((kind) => {
                const list = kind === 'paper' ? data.papers ?? [] : data.repos ?? []
                if (list.length === 0) return null
                return (
                  <section key={kind} className="mo-discover-group">
                    <h3>{kind === 'paper' ? <BookOpenText aria-hidden="true" /> : <FolderGit2 aria-hidden="true" />}{kind === 'paper' ? '论文' : '代码仓库'}<span>{list.length}</span></h3>
                    <ul className="mo-discover-list">
                      {list.map((item, i) => (
                        <DiscoverRow key={item.key} item={item} index={i} checked={Boolean(picked[item.key])} onToggle={() => toggle(item)} />
                      ))}
                    </ul>
                  </section>
                )
              })}
            </>
          ) : null}
          {!running && !data ? <p className="mo-nb-muted px-1 py-6 text-center text-sm">输入目标后点「发现」。</p> : null}
        </div>
        <footer className="mo-discover-foot">
          <span className="mo-nb-muted text-xs">{pickedList.length ? `已选 ${pickedList.length} 个` : '勾选要加入的来源'}</span>
          {netFail ? (
            <span role="alert" className="text-xs text-[var(--mo-danger)]">
              网络问题导致加入失败。<Link to={routePaths.settingsSection('network')} className="underline">去「设置 → 网络」检测</Link>
            </span>
          ) : null}
          {batch.error ? <span role="alert" className="text-xs text-[var(--mo-danger)]">{notebookErrorText(batch.error, '加入失败')}</span> : null}
          <Button type="button" variant="ghost" onClick={dismiss}>关闭</Button>
          <Button type="button" disabled={pickedList.length === 0 || batch.isPending || pickedList.length > 10} onClick={addPicked}>
            {batch.isPending ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : null}
            {batch.isPending ? '正在加入…' : pickedList.length ? `加入 ${pickedList.length} 个来源` : '加入来源'}
          </Button>
        </footer>
      </DialogContent>
    </Dialog>
  )
}

function DiscoverRow({ item, index, checked, onToggle }: { item: DiscoverItem; index: number; checked: boolean; onToggle: () => void }) {
  const meta = item.kind === 'paper' ? authorLine(item) : [item.language, item.stars ? `★ ${item.stars.toLocaleString()}` : ''].filter(Boolean).join(' · ')
  return (
    <li className={`mo-discover-item ${checked ? 'is-picked' : ''} ${item.in_notebook ? 'is-in' : ''}`} style={{ animationDelay: `${Math.min(index, 8) * 30}ms` }}>
      <label>
        {item.in_notebook ? (
          <span className="mo-discover-in" aria-label="已在笔记本中"><CheckIcon aria-hidden="true" /></span>
        ) : (
          <Check checked={checked} onChange={onToggle} aria-label={`选择 ${item.title}`} />
        )}
        <span className="min-w-0">
          <b className="line-clamp-2">{item.title}</b>
          <small>
            {meta}
            {item.kind === 'paper' && item.role && ROLE_LABEL[item.role] ? <span className="ui-tag">{ROLE_LABEL[item.role]}</span> : null}
            {item.kind === 'paper' && item.fulltext === false ? <span className="ui-tag">可能仅摘要</span> : null}
            {item.in_notebook ? <span className="ui-tag">已在笔记本</span> : null}
          </small>
          {item.reason ? <em>{item.reason}</em> : item.description ? <em>{item.description}</em> : null}
        </span>
        {item.url ? (
          <a href={item.url} target="_blank" rel="noreferrer noopener" className="mo-discover-link" onClick={(e) => e.stopPropagation()} aria-label={`打开 ${item.title}`}>
            {item.kind === 'repo' ? 'GitHub' : '原文'}
          </a>
        ) : null}
      </label>
    </li>
  )
}

const NETWORK_CODES = /^(REPO|URL)_(FAKE_IP_BLOCKED|PROXY_UNREACHABLE|TIMEOUT|UNREACHABLE|BLOCKED|URL_BLOCKED)$/

function isNetworkFailure(code: string | undefined): boolean {
  return Boolean(code && NETWORK_CODES.test(code))
}
