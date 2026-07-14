import { Archive, ChevronLeft, ChevronRight, MessageSquarePlus, Radio } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { isApiConfigured } from '@/api/client'
import { useArchiveConversation, useConversations } from '@/api/conversations'
import { routePaths } from '@/app/routePaths'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import type { Conversation } from '@/types/agent'

import { getAgentConnectionPresentation } from '../connectionPresentation'

const PAGE_SIZE = 20

function conversationTitle(conversation: Conversation) {
  return conversation.title?.trim() || '未命名会话'
}

function conversationStatus(conversation: Conversation) {
  if (conversation.status === 'responding') return '回复中'
  if (conversation.status === 'waiting_user') return '等待你确认'
  if (conversation.status === 'failed') return '需要恢复'
  if (conversation.status === 'archived') return '已归档'
  return '可继续'
}

function parseCursor(cursor: string | null): number | null {
  if (cursor === null) return null
  const value = Number(cursor)
  return Number.isSafeInteger(value) && value >= 0 ? value : null
}

function ConversationRow({
  conversation,
  displayIndex,
  activeConversationId,
}: {
  conversation: Conversation
  displayIndex: number
  activeConversationId?: string
}) {
  const archiveConversation = useArchiveConversation()
  const [dialogOpen, setDialogOpen] = useState(false)
  const [archiveFailed, setArchiveFailed] = useState(false)
  const title = conversationTitle(conversation)
  const archived = conversation.status === 'archived'
  const active = conversation.id === activeConversationId
  const index = `C-${String(displayIndex + 1).padStart(2, '0')}`

  const confirmArchive = async () => {
    setArchiveFailed(false)
    try {
      await archiveConversation.mutateAsync(conversation.id)
      setDialogOpen(false)
    } catch {
      setArchiveFailed(true)
    }
  }

  const content = (
    <>
      <span className="mo-conversation-index" aria-hidden="true">{index}</span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-semibold">{title}</span>
        <span className="mo-conversation-meta">
          <span>{conversationStatus(conversation)}</span>
          <span aria-hidden="true">·</span>
          <span>{conversation.last_message_seq} 条消息</span>
        </span>
      </span>
      <span className="mo-conversation-node" aria-hidden="true" />
    </>
  )

  return (
    <li aria-label={`会话：${title}`} className="mo-conversation-row group">
      <div className="flex min-w-0 items-center gap-1">
        {archived ? (
          <div aria-disabled="true" className="mo-conversation-link opacity-50">{content}</div>
        ) : (
          <Link
            to={routePaths.agent.conversation(conversation.id)}
            className="mo-conversation-link"
            aria-current={active ? 'page' : undefined}
          >
            {content}
          </Link>
        )}

        {!archived ? (
          <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
            <DialogTrigger asChild>
              <Button
                type="button"
                size="icon"
                variant="ghost"
                className="shrink-0 opacity-70 sm:opacity-0 sm:group-hover:opacity-100 sm:focus-visible:opacity-100"
                aria-label={`归档 ${title}`}
              >
                <Archive aria-hidden="true" />
              </Button>
            </DialogTrigger>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>归档这个会话？</DialogTitle>
                <DialogDescription>
                  “{title}”归档后将无法继续发送消息。已有记录仍由后端保留。
                </DialogDescription>
              </DialogHeader>
              {archiveFailed ? <p role="alert" className="text-sm text-[var(--mo-danger)]">暂时无法归档，请稍后重试。</p> : null}
              <DialogFooter>
                <DialogClose asChild><Button type="button" variant="outline">取消</Button></DialogClose>
                <Button type="button" variant="destructive" disabled={archiveConversation.isPending} onClick={() => void confirmArchive()}>
                  确认归档
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        ) : null}
      </div>
    </li>
  )
}

function ConversationSkeleton() {
  return (
    <div role="status" aria-label="正在加载会话" className="space-y-2 py-3">
      <span className="sr-only">正在加载会话</span>
      {Array.from({ length: 4 }, (_, index) => (
        <div key={index} data-testid="conversation-skeleton" className="mo-conversation-skeleton">
          <span>C-{String(index + 1).padStart(2, '0')}</span>
          <i />
        </div>
      ))}
    </div>
  )
}

export function ConversationSidebar() {
  const { conversationId } = useParams<{ conversationId: string }>()
  const [cursor, setCursor] = useState<number | null>(null)
  const [cursorHistory, setCursorHistory] = useState<Array<number | null>>([])
  const conversations = useConversations({ limit: PAGE_SIZE, cursor })
  const parsedNextCursor = parseCursor(conversations.data?.next_cursor ?? null)
  const visitedCursors = new Set(cursorHistory)
  visitedCursors.add(cursor)
  const nextCursor = parsedNextCursor !== null && parsedNextCursor > (cursor ?? 0) && !visitedCursors.has(parsedNextCursor)
    ? parsedNextCursor
    : null
  const errorPresentation = conversations.isError
    ? getAgentConnectionPresentation(conversations.error, isApiConfigured())
    : null

  const goForward = () => {
    if (nextCursor === null || conversations.isFetching) return
    setCursorHistory((history) => [...history, cursor])
    setCursor(nextCursor)
  }

  const goBack = () => {
    const previous = cursorHistory.at(-1) ?? null
    setCursor(previous)
    setCursorHistory(cursorHistory.slice(0, -1))
  }

  return (
    <nav aria-label="Agent 会话" className="mo-conversation-atlas">
      <div className="mo-conversation-header">
        <div className="min-w-0">
          <p className="mo-conversation-kicker"><Radio aria-hidden="true" /> Conversation atlas</p>
          <h2 className="truncate text-lg font-semibold">研究会话</h2>
          <p className="mt-1 text-xs text-[var(--mo-ink-muted)]">索引你的问题、证据与下一步</p>
        </div>
        <Button asChild size="icon" variant="outline">
          <Link to={routePaths.agent.new()} aria-label="新建会话"><MessageSquarePlus aria-hidden="true" /></Link>
        </Button>
      </div>

      <div className="mo-conversation-scroll">
        {conversations.isLoading ? <ConversationSkeleton /> : null}
        {errorPresentation ? (
          <div role="alert" className={`mo-connection-plate mo-connection-plate--${errorPresentation.kind}`}>
            <span className="mo-connection-code" aria-hidden="true">LINK / 00</span>
            <h3>{errorPresentation.title}</h3>
            <p>{errorPresentation.description}</p>
            {errorPresentation.canRetry ? (
              <Button type="button" size="sm" variant="outline" onClick={() => void conversations.refetch()}>重新连接</Button>
            ) : null}
          </div>
        ) : null}
        {!conversations.isLoading && !conversations.isError && conversations.data?.items.length === 0 ? (
          <div className="mo-conversation-empty">
            <span aria-hidden="true">C-00</span>
            <p>尚无研究轨迹。</p>
            <Link to={routePaths.agent.new()}>从一个问题开始 →</Link>
          </div>
        ) : null}
        {conversations.data?.items.length ? (
          <ul className="min-w-0">
            {conversations.data.items.map((conversation, index) => (
              <ConversationRow
                key={conversation.id}
                conversation={conversation}
                displayIndex={index}
                activeConversationId={conversationId}
              />
            ))}
          </ul>
        ) : null}
      </div>

      <div className="mo-conversation-pagination">
        <Button type="button" size="sm" variant="ghost" disabled={cursorHistory.length === 0 || conversations.isFetching} onClick={goBack} aria-label="上一页">
          <ChevronLeft aria-hidden="true" />上一页
        </Button>
        <span aria-hidden="true">{String(cursorHistory.length + 1).padStart(2, '0')} / INDEX</span>
        <Button type="button" size="sm" variant="ghost" disabled={nextCursor === null || conversations.isFetching} onClick={goForward} aria-label="下一页">
          下一页<ChevronRight aria-hidden="true" />
        </Button>
      </div>
    </nav>
  )
}
