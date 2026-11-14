import { ArrowUpRight, Folder, GitBranch, Trash2 } from 'lucide-react'
import { useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import { type ReproRun, type ReproStatus, useDeleteReproHistory, useReproRuns } from '@/api/repro'
import { MOError } from '@/api/client'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { QueryState } from '@/components/common/QueryState'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'

import { reproHistoryHref, useReproHistoryPosition } from './reproHistoryNavigation'
import { useReproPreparation } from './reproPreparation'
import { STATUS_ZH } from './reproView'

const historyDate = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
const canResume = new Set(['pending', 'preparing', 'running', 'needs_user', 'awaiting_approval', 'approved'])
const statuses = Object.entries(STATUS_ZH) as [ReproStatus, string][]

function verification(run: ReproRun) {
  if (run.verdict === 'partially_reproduced') return '部分验证'
  if (run.verdict === 'blocked') return '验收受阻'
  if (run.verdict === 'reproduced') return '已复现'
  if (run.verdict === 'not_reproduced') return '未复现'
  if (run.verdict === 'diagnosed') return '已诊断'
  return '未验证'
}

function RunHistoryDetails({ run }: { run: ReproRun }) {
  const target = run.plan?.target ?? run.verification_target
  const goal = run.plan?.experiment_design?.objective || target?.description || run.plan?.notes
  const timestamp = new Date((run.finished ?? run.started) * 1000)
  return (
    <>
      <div className="repro-history-source">
      <span className="repro-history-source-icon">{run.repo_url && !run.repo_url.startsWith('source:')
        ? <GitBranch size={18} aria-hidden="true" /> : <Folder size={18} aria-hidden="true" />}</span>
      <strong className="repro-history-row-title">{run.title}</strong>
      {run.repo_url && !run.repo_url.startsWith('source:') ? <span className="repro-history-detail" title={run.repo_url}>{run.repo_url}</span> : null}
      <span className="repro-history-goal" title={goal || undefined}>{goal?.length && goal.length > 180 ? `${goal.slice(0, 180)}…` : goal || '未记录目标'}</span>
      </div>
      <span className="repro-history-metadata">
        <span>第 {run.attempt ?? 1} 次尝试</span>
        {Number.isFinite(timestamp.valueOf()) ? <span>{run.finished ? '结束' : '开始'} <time dateTime={timestamp.toISOString()}>{historyDate.format(timestamp)}</time></span> : null}
      </span>
      <span className="repro-history-outcome">
        <span className="repro-history-status-line"><span className="repro-history-caption">运行</span><span className="m3-badge">{STATUS_ZH[run.status] ?? '状态未知'}</span></span>
        <span className="repro-history-verdict-line"><span className="repro-history-caption">验收</span><strong>{verification(run)}</strong></span>
        <small>{target?.kind === 'test_suite' || run.verification?.kind === 'test_suite' ? '指定测试' : target || run.verification?.kind === 'readme_example' ? 'README 示例' : '探索性验证'}
          {run.verification?.target_verified ? ` · ${run.verification.kind === 'test_suite' ? '目标测试已验证' : '示例已验证'}` : ' · 固定目标未验证'}</small>
      </span>
    </>
  )
}

export function ReproHistory() {
  const navigate = useNavigate()
  const { search, state } = useLocation()
  const params = new URLSearchParams(search)
  const q = (params.get('q') ?? '').trim().slice(0, 500)
  const status = statuses.find(([value]) => value === params.get('status'))?.[0]
  const cursor = params.get('cursor') || undefined
  const href = reproHistoryHref({ q, status, cursor })
  const [draft, setDraft] = useState(q)
  const [deleteTarget, setDeleteTarget] = useState<ReproRun | null>(null)
  const deleteHistory = useDeleteReproHistory()
  const deleteButton = useRef<HTMLButtonElement>(null)
  const [reconciling] = useState(() => Boolean(state?.reproReconcile))
  const previous = (state?.reproHistoryPrevious as string[] | undefined)
    ?? (useReproHistoryPosition.getState()?.href === href ? useReproHistoryPosition.getState()?.previous : undefined)
    ?? []
  const unknown = useReproPreparation((value) => value.phase === 'unknown')
  const runs = useReproRuns({ limit: 25, q, status, cursor }, { forceRefresh: reconciling })
  const page = runs.data
  const activeProjects = new Set(page?.items.filter((run) => run.status === 'preparing' || run.status === 'running')
    .map((run) => run.project_id))
  const modern = page != null && 'next_cursor' in page
  const invalidCursor = cursor && runs.error instanceof MOError && runs.error.errorCode === 'INVALID_CURSOR'
  const region = useRef<HTMLElement>(null)
  const restored = useRef(false)
  const composing = useRef(false)

  useLayoutEffect(() => {
    if (restored.current || !page) return
    const saved = useReproHistoryPosition.getState()
    const scroller = region.current?.closest('main')
    const row = [...(region.current?.querySelectorAll<HTMLAnchorElement>('a[data-run-id]') ?? [])]
      .find((link) => link.dataset.runId === saved?.selected)
    if (saved?.href === href) {
      row?.focus({ preventScroll: true })
      if (scroller) scroller.scrollTop = saved.scroll
    } else if (scroller) {
      scroller.scrollTop = 0
    }
    restored.current = true
  }, [href, page])

  function changePage(nextHref: string, trail: string[] = []) {
    if (href === nextHref) return
    useReproHistoryPosition.setState({ href: nextHref, scroll: 0, previous: trail }, true)
    navigate(nextHref, { state: { reproHistoryPrevious: trail, reproReconcile: reconciling } })
  }

  function savePosition(selected?: string) {
    useReproHistoryPosition.setState({
      href, scroll: region.current?.closest('main')?.scrollTop ?? 0, selected, previous,
    }, true)
  }

  function searchHistory(event: FormEvent) {
    event.preventDefault()
    if (!composing.current) changePage(reproHistoryHref({ q: draft.trim(), status }))
  }

  const canReopen = unknown && reconciling && !cursor && !q && !status
    && runs.isFetchedAfterMount && runs.isSuccess && !runs.isFetching

  async function confirmDelete() {
    if (!deleteTarget) return
    try {
      const result = await deleteHistory.mutateAsync(deleteTarget.id)
      const lastCreated = useReproPreparation.getState().createdId
      if (lastCreated && result.deleted_run_ids.includes(lastCreated)) useReproPreparation.setState({ createdId: undefined })
      setDeleteTarget(null)
      region.current?.querySelector<HTMLInputElement>('#repro-history-search')?.focus({ preventScroll: true })
    } catch {
      // The confirmation dialog displays the failure and remains open.
    }
  }

  return (
    <section ref={region} aria-labelledby="repro-history-heading" className="repro-history">
      <h2 className="m3-section-title" id="repro-history-heading">历史记录</h2>
      {page && !modern ? <ActionFeedback state="waiting" title="仅显示最近记录" description="此服务暂未提供分页和全历史筛选。" /> : null}
      <form className="repro-history-filter" onSubmit={searchHistory}
        onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }}
        onKeyDown={(event) => {
          if (event.target instanceof HTMLInputElement && event.key === 'Enter'
            && !shouldSubmitOnEnter(event, composing.current)) event.preventDefault()
        }}>
        <div className="m3-field">
          <label htmlFor="repro-history-search">搜索复现历史</label>
          <input id="repro-history-search" type="text" maxLength={500} placeholder="仓库、目标或运行 ID" value={draft}
            disabled={page != null && !modern} onChange={(event) => setDraft(event.target.value)} />
        </div>
        <div className="m3-field">
          <label htmlFor="repro-history-status">运行状态</label>
          <select id="repro-history-status" value={status ?? ''} disabled={page != null && !modern}
            onChange={(event) => changePage(reproHistoryHref({ q: draft.trim(), status: (event.target.value || undefined) as ReproStatus | undefined }))}>
            <option value="">全部状态</option>
            {statuses.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </div>
        <button className="m3-btn m3-btn--outlined" type="submit" disabled={page != null && !modern}>搜索</button>
      </form>
      {unknown && reconciling ? <ActionFeedback state="unknown"
        description="请先查看最新尝试。历史记录无法确认某条记录是否来自上次请求，即使没找到，新建仍可能产生重复尝试。"
        action={canReopen ? <button type="button" className="m3-btn m3-btn--outlined" onClick={() => {
          useReproPreparation.setState({ phase: 'idle' })
          navigate(routePaths.repro.list())
        }}>返回草稿并允许新建</button> : undefined} /> : null}
      {invalidCursor ? <ActionFeedback state="read-error" description="历史分页位置已失效。"
        action={<button type="button" className="m3-btn m3-btn--outlined" onClick={() => changePage(reproHistoryHref({ q, status }))}>返回第一页</button>} /> : (
        <QueryState
          isLoading={runs.isLoading} isError={runs.isError} error={runs.error} hasData={Boolean(page)}
          loadingDescription="正在读取复现历史。" onRetry={() => void runs.refetch()}
          isEmpty={Boolean(page && !page.items.length && !q && !status && !cursor)}
          isNoMatch={Boolean(page && !page.items.length && (q || status || cursor))}
          emptyDescription={q || status || cursor ? '没有匹配的记录。' : '还没有记录。'}
        >
          <ul className="repro-history-list">
            {page?.items.map((run) => <li key={run.id} className="repro-history-item">
              <Link to={routePaths.repro.run(run.id)} state={{ reproHistoryHref: href }} onClick={() => savePosition(run.id)}
                className="repro-history-row" data-verdict={run.verdict} data-testid="repro-run-link" data-run-id={run.id}>
                <RunHistoryDetails run={run} />
                <span className="repro-history-open">{!run.readonly && canResume.has(run.status) ? '继续' : '查看'}<ArrowUpRight size={16} aria-hidden="true" /></span>
              </Link>
              {!activeProjects.has(run.project_id) ? <button type="button" className="m3-btn m3-btn--text repro-history-delete"
                aria-label={`删除复现历史：${run.title}`} onClick={(event) => {
                  deleteButton.current = event.currentTarget
                  deleteHistory.reset()
                  setDeleteTarget(run)
                }}><Trash2 size={16} aria-hidden="true" />删除</button> : null}
            </li>)}
          </ul>
        </QueryState>
      )}
      {modern && (cursor || page.next_cursor) ? <nav aria-label="历史分页" className="repro-history-pages">
        <button type="button" className="m3-btn m3-btn--outlined" disabled={!cursor}
          onClick={() => changePage(reproHistoryHref({ q, status, cursor: previous.at(-1) }), previous.slice(0, -1))}>
          {cursor && !previous.length ? '返回第一页' : '上一页'}
        </button>
        <button type="button" className="m3-btn m3-btn--outlined" disabled={!page.next_cursor}
          onClick={() => changePage(reproHistoryHref({ q, status, cursor: page.next_cursor ?? undefined }), [...previous, cursor ?? ''])}>下一页</button>
      </nav> : null}
      <Dialog open={Boolean(deleteTarget)} onOpenChange={(open) => {
        if (!open && !deleteHistory.isPending) setDeleteTarget(null)
      }}>
        <DialogContent returnFocusRef={deleteButton}>
          <DialogHeader>
            <DialogTitle>删除复现历史？</DialogTitle>
            <DialogDescription>将删除「{deleteTarget?.title}」的全部尝试及报告记录。仓库来源、工作区文件和关联笔记本会保留。</DialogDescription>
          </DialogHeader>
          {deleteHistory.isError ? <ActionFeedback state="submit-error" description={deleteHistory.error instanceof MOError && deleteHistory.error.errorCode === 'RUN_BUSY'
            ? '同一复现还有尝试正在执行，请结束后再删除。' : '无法确认删除结果，请重新读取历史记录。'} /> : null}
          <DialogFooter>
            <Button variant="outline" disabled={deleteHistory.isPending} onClick={() => setDeleteTarget(null)}>取消</Button>
            <Button variant="destructive" disabled={deleteHistory.isPending} onClick={() => void confirmDelete()}>
              {deleteHistory.isPending ? '正在删除…' : '确认删除'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
