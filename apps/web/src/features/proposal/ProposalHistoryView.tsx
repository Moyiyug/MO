import { useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, Search, Trash2 } from 'lucide-react'

import { MOError } from '@/api/client'
import { useDeleteProposal, useProposals } from '@/api/proposals'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { LoaderBlock } from '@/components/ui/loading'
import type { ProposalSummary } from '@/types/proposal'

import { ProposalCard } from './ProposalCard'
import { ProposalClothReveal } from './ProposalClothReveal'
import { STAGE_ZH, displayTitle } from './proposalDisplay'

export function ProposalHistoryView() {
  const list = useProposals()
  const remove = useDeleteProposal()
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const [selected, setSelected] = useState<ProposalSummary | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const deleting = useRef(false)
  const sorted = useMemo(() => {
    const rows = [...(list.data ?? [])]
    rows.sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)))
    return rows
  }, [list.data])
  const items = useMemo(() => {
    const needle = q.trim().toLowerCase()
    if (!needle) return sorted
    return sorted.filter((p) =>
      `${displayTitle(p)} ${p.seed} ${p.direction ?? ''} ${STAGE_ZH[p.stage]}`.toLowerCase().includes(needle),
    )
  }, [sorted, q])
  const open = (p: ProposalSummary) => navigate(routePaths.proposal(p.conversation_id), { state: { returnToPreviousEntry: true } })
  const selectedTitle = selected && displayTitle(selected)

  async function confirmDelete() {
    if (!selected || deleting.current) return
    deleting.current = true
    setDeleteError(null)
    try {
      await remove.mutateAsync(selected.conversation_id)
      trigger.current = null
      setSelected(null)
    } catch (error) {
      setDeleteError(error instanceof MOError && error.errorCode === 'PROPOSAL_BUSY'
        ? '这条开题仍有进行中的对话，请结束后重试。'
        : '暂时无法确认删除结果，请重试。')
    } finally {
      deleting.current = false
    }
  }

  return (
    <ProposalClothReveal>
    <div className="mo-pr-history">
      <header className="mo-pr-history-bar">
        <Link to={routePaths.proposals()} className="mo-pr-history-back">
          <ArrowLeft aria-hidden="true" /> 返回
        </Link>
        <div className="proposal-archive-title"><h1 className="m3-page-title">全部开题</h1><p>让每一个想法，都有迹可循。<span>{sorted.length} 个开题</span></p></div>
        <label className="mo-pr-history-search">
          <Search aria-hidden="true" />
          <input
            ref={search}
            aria-label="搜索开题"
            placeholder="搜索标题或想法"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
      </header>
      <section className="mo-pr-history-grid" aria-label="开题列表">
        {list.isLoading ? <LoaderBlock /> : null}
        {list.isError ? (
          <div className="m3-state">
            <p role="alert">{list.data ? '开题历史刷新失败。下方显示上次加载的记录。' : '开题历史暂时无法加载。'}</p>
            <button type="button" className="m3-btn m3-btn--outlined" disabled={list.isFetching} onClick={() => void list.refetch()}>
              重试
            </button>
          </div>
        ) : null}
        {list.data && items.length === 0 && (!list.isError || sorted.length > 0) ? (
          <div className="m3-state">
            {sorted.length > 0 ? (
              <>
                <p>没有匹配的开题。</p>
                <button type="button" className="m3-btn m3-btn--outlined" onClick={() => setQ('')}>清除搜索</button>
              </>
            ) : (
              <>
                <p>还没有开题。</p>
                <Link className="m3-btn m3-btn--outlined" to={routePaths.newProposal()}>前往开题首页</Link>
              </>
            )}
          </div>
        ) : null}
        <ul>
          {items.map((p) => (
            <li key={p.id} className="mo-pr-history-item">
              <ProposalCard proposal={p} variant="grid" onOpen={open} />
              <Button type="button" variant="ghost" size="icon" className="m3-proposal-history-delete"
                aria-label={`删除开题「${displayTitle(p)}」`} title="删除开题"
                onClick={(event) => {
                  trigger.current = event.currentTarget
                  setDeleteError(null)
                  setSelected(p)
                }}>
                <Trash2 aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      </section>
      <Dialog open={selected !== null} onOpenChange={(next) => { if (!next && !deleting.current) setSelected(null) }}>
        <DialogContent className="max-w-md" onOpenAutoFocus={(event) => {
          event.preventDefault()
          cancel.current?.focus()
        }} onCloseAutoFocus={(event) => {
          event.preventDefault()
          const target = trigger.current?.isConnected ? trigger.current : search.current
          target?.focus({ preventScroll: true })
        }}>
          <DialogHeader>
            <DialogTitle className="[overflow-wrap:anywhere]">删除「{selectedTitle}」？</DialogTitle>
            <DialogDescription>这条开题将归档并从历史移除。已派生的研究任务仍可使用，原链接可继续查看。</DialogDescription>
          </DialogHeader>
          {deleteError ? <ActionFeedback state="submit-error" title="未能删除开题" description={deleteError} /> : null}
          <DialogFooter>
            <Button ref={cancel} type="button" variant="outline" disabled={remove.isPending} onClick={() => setSelected(null)}>取消</Button>
            <Button type="button" variant="destructive" disabled={remove.isPending} onClick={() => void confirmDelete()}>
              {remove.isPending ? '正在删除…' : '删除'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
    </ProposalClothReveal>
  )
}
