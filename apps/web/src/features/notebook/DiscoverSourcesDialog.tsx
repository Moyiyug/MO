import { BookOpenText, Check as CheckIcon, FolderGit2, LoaderCircle, Sparkles } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { useBatchAddSources, useDiscoverRun, useStartDiscover } from '@/api/notebooks'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { Check } from '@/components/ui/check'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'
import { useAgentUiStore } from '@/stores/agentUiStore'
import type { DiscoverItem } from '@/types/notebook'

import { isSourceNetworkFailure, sourceImportError } from './sourceImportError'
import { notebookWriteUnconfirmed } from './notebookWrites'

const ROLE_LABEL: Record<string, string> = {
  original: '原始论文',
  survey: '综述',
  benchmark: '基准',
  improvement: '改进',
  related: '相关',
}

const MAX_BATCH = 10

type ItemOutcome = { state: 'added' | 'failed' | 'unknown'; error?: string }

function authorLine(item: DiscoverItem): string {
  const first = item.authors?.[0]?.split(/\s+/).slice(-1)[0]
  const who = first ? `${first}${(item.authors?.length ?? 0) > 1 ? ' 等' : ''}` : ''
  return [who, item.year ? String(item.year) : '', item.venue ?? ''].filter(Boolean).join(' · ')
}

export function DiscoverSourcesDialog({ notebookId }: { notebookId: string }) {
  const state = useAgentUiStore((store) => store.discover)
  if (state?.notebookId !== notebookId) return null
  return <DiscoverSession key={notebookId} notebookId={notebookId} prefill={state.goal} />
}

function DiscoverSession({ notebookId, prefill }: { notebookId: string; prefill?: string }) {
  const run = useDiscoverRun(notebookId)
  const start = useStartDiscover()
  const batch = useBatchAddSources()
  const submitting = useRef(false)
  const composing = useRef(false)
  const trigger = useRef(document.activeElement instanceof HTMLElement ? document.activeElement : null)
  const [draft, setGoal] = useState<string | null>(null)
  const [selection, setSelection] = useState<{ runId: string; keys: string[] } | null>(null)
  const [outcomes, setOutcomes] = useState<Record<string, ItemOutcome>>({})
  const [checkingSelection, setCheckingSelection] = useState(false)
  const [selectionChanged, setSelectionChanged] = useState(false)
  const [unconfirmedRun, setUnconfirmedRun] = useState<{ previousId?: string } | null>(null)
  const data = run.data
  const running = data?.status === 'running' || start.isPending
  const busy = running || checkingSelection || batch.isPending
  const verified = run.isSuccess && !run.isFetching && data?.status === 'done'
  const startUnknown = Boolean(unconfirmedRun && (unconfirmedRun.previousId === data?.id || !data))
  const goal = draft ?? prefill ?? data?.goal ?? ''
  const items = [...(data?.papers ?? []), ...(data?.repos ?? [])]
  const picked = selection?.runId === data?.id ? selection?.keys ?? [] : []
  const eligible = (item: DiscoverItem) => !item.in_notebook && (!outcomes[item.add_ref] || outcomes[item.add_ref].state === 'failed')
  const pickedList = items.filter((item) => picked.includes(item.key) && eligible(item))
  const networkFailed = items.some((item) => eligible(item) && isSourceNetworkFailure(outcomes[item.add_ref]?.error))
  const knownOutcomes = items.flatMap((item) => {
    const outcome = outcomes[item.add_ref]
    return outcome && (!item.in_notebook || outcome.state === 'added') ? [outcome] : []
  })
  const added = knownOutcomes.filter((outcome) => outcome.state === 'added').length
  const failed = knownOutcomes.filter((outcome) => outcome.state === 'failed').length
  const unresolved = items.some((item) => !item.in_notebook && outcomes[item.add_ref]?.state === 'unknown')
  const dismiss = () => {
    if (!batch.isPending && !submitting.current) useAgentUiStore.getState().closeDiscover()
  }

  function submit(event: React.FormEvent) {
    event.preventDefault()
    const text = goal.trim()
    if (text.length < 2 || busy || startUnknown || submitting.current || composing.current) return
    setGoal(text)
    setSelectionChanged(false)
    submitting.current = true
    start.mutate({ notebookId, goal: text, kinds: ['paper', 'repo'] }, {
      onError: (error) => {
        if (notebookWriteUnconfirmed(error)) {
          setUnconfirmedRun({ previousId: data?.id })
          void run.refetch()
        }
      },
      onSettled: () => { submitting.current = false },
    })
  }

  async function addPicked() {
    if (!verified || busy || startUnknown || submitting.current || !data || pickedList.length === 0 || pickedList.length > MAX_BATCH) return
    submitting.current = true
    setCheckingSelection(true)
    setSelectionChanged(false)
    setGoal(goal)
    try {
      const refreshed = await run.refetch({ cancelRefetch: false })
      if (!refreshed.isSuccess) return
      const current = refreshed.data
      if (!current || current.id !== data.id || current.status !== 'done') {
        setSelectionChanged(true)
        return
      }
      const candidates = new Map([...(current.papers ?? []), ...(current.repos ?? [])].map((item) => [item.key, item]))
      const currentPicks = pickedList.flatMap((selected) => {
        const item = candidates.get(selected.key)
        return item && item.add_ref === selected.add_ref && item.kind === selected.kind && eligible(item) ? [item] : []
      })
      if (currentPicks.length !== pickedList.length) {
        setSelection({ runId: data.id, keys: currentPicks.map((item) => item.key) })
        setSelectionChanged(true)
        return
      }
      try {
        const request = batch.mutateAsync({
          notebookId,
          items: currentPicks.map((item) => ({ kind: item.kind, ref: item.add_ref })),
        })
        setCheckingSelection(false)
        const result = await request
        const results = new Map(result.results.map((item) => [item.ref, item]))
        setOutcomes((previous) => {
          const next = { ...previous }
          for (const item of currentPicks) {
            const entry = results.get(item.add_ref)
            next[item.add_ref] = entry ? { state: entry.ok ? 'added' : 'failed', error: entry.error } : { state: 'unknown' }
          }
          return next
        })
        setSelection({
          runId: data.id,
          keys: currentPicks.filter((item) => results.get(item.add_ref)?.ok === false).map((item) => item.key),
        })
        if (currentPicks.some((item) => !results.has(item.add_ref))) void run.refetch()
      } catch (error) {
        if (notebookWriteUnconfirmed(error)) {
          setOutcomes((previous) => ({
            ...previous,
            ...Object.fromEntries(currentPicks.map((item) => [item.add_ref, { state: 'unknown' as const }])),
          }))
          void run.refetch()
        }
      }
    } finally {
      submitting.current = false
      setCheckingSelection(false)
    }
  }

  function toggle(item: DiscoverItem) {
    if (busy || startUnknown || submitting.current || !eligible(item) || !data) return
    const keys = pickedList.map((choice) => choice.key)
    if (!keys.includes(item.key) && keys.length >= MAX_BATCH) return
    setSelectionChanged(false)
    setSelection({ runId: data.id, keys: keys.includes(item.key) ? keys.filter((key) => key !== item.key) : [...keys, item.key] })
  }

  return (
    <Dialog open onOpenChange={(next) => { if (!next) dismiss() }}>
      <DialogContent className="m3-discover max-w-2xl" returnFocusRef={trigger}>
        <DialogHeader>
          <DialogTitle>发现来源</DialogTitle>
          <DialogDescription>按学习目标查找论文和代码仓库，最多一次加入 {MAX_BATCH} 个来源。</DialogDescription>
        </DialogHeader>
        <form className="m3-source-field-actions" onSubmit={submit}>
          <Input
            autoFocus
            aria-label="学习目标"
            placeholder="例如：理解 HNSW 的检索原理"
            value={goal}
            maxLength={300}
            onChange={(event) => setGoal(event.target.value)}
            onCompositionStart={() => { composing.current = true }}
            onCompositionEnd={() => { composing.current = false }}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !shouldSubmitOnEnter(event, composing.current)) event.preventDefault()
            }}
            disabled={busy}
          />
          <Button type="submit" variant="outline" disabled={goal.trim().length < 2 || busy || startUnknown}>
            {running ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Sparkles aria-hidden="true" />}
            {running ? '正在发现…' : data ? '重新发现' : '发现'}
          </Button>
        </form>
        <div className="m3-discover-results" aria-busy={running}>
          {startUnknown ? <ActionFeedback state="unknown" description="暂时无法确认是否已开始发现。"
            action={<Button type="button" size="sm" variant="outline" onClick={() => void run.refetch()}>核对最新结果</Button>} />
            : start.isError && !notebookWriteUnconfirmed(start.error) ? <ActionFeedback state="submit-error" title="发现请求失败" description="学习目标已保留，可以重试。" /> : null}
          {run.isError ? <ActionFeedback state={data ? 'stale' : 'read-error'} description="暂时无法读取发现结果。"
            action={<Button type="button" size="sm" variant="outline" onClick={() => void run.refetch()}>重试读取</Button>} /> : null}
          {checkingSelection || (data?.status === 'done' && run.isFetching) ? <ActionFeedback state="loading" title="正在核对候选来源" /> : null}
          {selectionChanged ? <ActionFeedback state="stale" title="候选资格已变化" description="请检查最新候选和勾选，再加入来源。" /> : null}
          {running || run.isLoading ? <ActionFeedback state="loading" title={running ? '正在查找论文和代码仓库' : '正在读取发现结果'} /> : null}
          {!running && data?.status === 'failed' ? <ActionFeedback state="read-error" title="发现来源失败" description="可以按当前目标重新发现。" /> : null}
          {!running && !run.isError && !startUnknown && data?.status === 'done' && items.length === 0
            ? <ActionFeedback state="no-match" description="试试更具体的学习目标。" /> : null}
          {!running && data?.status === 'done' ? (
            <>
              {(data.notes ?? []).length > 0 ? <p className="m3-control-text text-m3-on-surface-variant">部分检索渠道暂时不可用。</p> : null}
              {(['paper', 'repo'] as const).map((kind) => {
                const list = items.filter((item) => item.kind === kind)
                if (list.length === 0) return null
                const Icon = kind === 'paper' ? BookOpenText : FolderGit2
                return (
                  <section key={kind} className="grid gap-2">
                    <h3 className="m3-control-text flex items-center gap-2 font-medium"><Icon className="size-4" aria-hidden="true" />{kind === 'paper' ? '论文' : '代码仓库'} · {list.length}</h3>
                    <ul className="grid gap-2">
                      {list.map((item) => (
                        <DiscoverRow key={item.key} item={item} outcome={outcomes[item.add_ref]}
                          disabled={busy || startUnknown || (!picked.includes(item.key) && pickedList.length === MAX_BATCH)}
                          checked={picked.includes(item.key) && eligible(item)} onToggle={() => toggle(item)} />
                      ))}
                    </ul>
                  </section>
                )
              })}
            </>
          ) : null}
        </div>
        <footer className="m3-discover-footer">
          {unresolved ? <ActionFeedback state="unknown" description="部分来源是否加入暂时无法确认。请刷新结果或回到来源列表核对。"
            action={<Button type="button" variant="outline" size="sm" onClick={() => void run.refetch()}>刷新结果</Button>} /> : null}
          {batch.isError && !notebookWriteUnconfirmed(batch.error) ? <ActionFeedback state="submit-error" title="加入来源失败" description="已保留选择，请重试。" /> : null}
          {added || failed ? <ActionFeedback state={failed ? 'submit-error' : 'success'}
            title={failed ? `已加入 ${added} 个来源，${failed} 个失败` : `已加入 ${added} 个来源`}
            description={networkFailed ? <Link className="underline" to={routePaths.settingsSection('network')}>去网络设置检测</Link> : undefined} /> : null}
          <div className="m3-discover-actions">
            <span className="m3-control-text text-m3-on-surface-variant">已选 {pickedList.length} 个</span>
            <Button type="button" disabled={!verified || busy || startUnknown || pickedList.length === 0} onClick={() => void addPicked()}>
              {batch.isPending ? '正在加入…' : pickedList.length ? `加入 ${pickedList.length} 个来源` : '加入来源'}
            </Button>
          </div>
        </footer>
      </DialogContent>
    </Dialog>
  )
}

function DiscoverRow({ item, checked, disabled, outcome, onToggle }: {
  item: DiscoverItem
  checked: boolean
  disabled: boolean
  outcome?: ItemOutcome
  onToggle: () => void
}) {
  const meta = item.kind === 'paper' ? authorLine(item) : [item.language, item.stars ? `★ ${item.stars.toLocaleString()}` : ''].filter(Boolean).join(' · ')
  const added = outcome?.state === 'added'
  const existing = added || item.in_notebook
  const reason = item.reason || item.description
  return (
    <li className="m3-discover-candidate" data-picked={checked || undefined}>
      <div className="m3-discover-candidate-main">
        {existing ? <span aria-label={added ? '已加入' : '已在笔记本中'}><CheckIcon className="size-4" aria-hidden="true" /></span>
          : <Check checked={checked} disabled={disabled || outcome?.state === 'unknown'} onChange={onToggle} aria-label={`选择 ${item.title}`} />}
        <div className="min-w-0 [overflow-wrap:anywhere]">
          <p className="m3-control-text font-medium">{item.title}</p>
          <div className="m3-discover-meta">
            {meta ? <span>{meta}</span> : null}
            {item.kind === 'paper' && item.role && ROLE_LABEL[item.role] ? <span>{ROLE_LABEL[item.role]}</span> : null}
            {item.kind === 'paper' && item.fulltext === false ? <span>可能仅摘要</span> : null}
            {existing ? <b>{added ? '已加入' : '已在笔记本'}</b> : null}
          </div>
          {!existing && outcome?.state === 'failed' ? <p className="m3-control-text text-m3-error"><b>加入失败</b> · {sourceImportError(outcome.error)}</p> : null}
          {!existing && outcome?.state === 'unknown' ? <p className="m3-control-text">结果待核对</p> : null}
          {reason ? <details className="m3-control-text"><summary>推荐理由</summary><p>{reason}</p></details> : null}
        </div>
        {item.url && /^https?:\/\//i.test(item.url) ? (
          <a href={item.url} target="_blank" rel="noreferrer noopener" className="m3-discover-link" aria-label={`打开 ${item.title}`}>
            {item.kind === 'repo' ? 'GitHub' : '原文'}
          </a>
        ) : null}
      </div>
    </li>
  )
}
