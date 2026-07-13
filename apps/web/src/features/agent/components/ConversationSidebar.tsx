import { Archive, ChevronLeft, ChevronRight, MessageSquarePlus } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import {
  useArchiveConversation,
  useConversations,
} from '@/api/conversations'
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

const PAGE_SIZE = 20

function conversationTitle(conversation: Conversation) {
  return conversation.title?.trim() || '未命名会话'
}

function parseCursor(cursor: string | null): number | null {
  if (cursor === null) return null
  const value = Number(cursor)
  return Number.isSafeInteger(value) && value >= 0 ? value : null
}

function ConversationRow({ conversation }: { conversation: Conversation }) {
  const archiveConversation = useArchiveConversation()
  const [dialogOpen, setDialogOpen] = useState(false)
  const [archiveFailed, setArchiveFailed] = useState(false)
  const title = conversationTitle(conversation)
  const archived = conversation.status === 'archived'

  const confirmArchive = async () => {
    setArchiveFailed(false)
    try {
      await archiveConversation.mutateAsync(conversation.id)
      setDialogOpen(false)
    } catch {
      setArchiveFailed(true)
    }
  }

  return (
    <li
      aria-label={`会话：${title}`}
      className="group min-w-0 border-b border-[var(--mo-line)] py-2 last:border-b-0"
    >
      <div className="flex min-w-0 items-center gap-1">
        {archived ? (
          <div
            aria-disabled="true"
            className="min-w-0 flex-1 px-2 py-2 opacity-55"
          >
            <p className="truncate text-sm font-medium">{title}</p>
            <p className="mt-0.5 text-xs text-[var(--mo-ink-muted)]">已归档</p>
          </div>
        ) : (
          <Link
            to={routePaths.agent.conversation(conversation.id)}
            className="min-w-0 flex-1 px-2 py-2 transition-colors hover:bg-blue-50/70 focus-visible:bg-blue-50/70"
          >
            <p className="truncate text-sm font-medium">{title}</p>
            <p className="mt-0.5 text-xs text-[var(--mo-ink-muted)]">
              {conversation.status === 'responding'
                ? '回复中'
                : conversation.status === 'waiting_user'
                  ? '等待你确认'
                  : conversation.status === 'failed'
                    ? '需要恢复'
                    : '可继续'}
            </p>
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
              {archiveFailed ? (
                <p role="alert" className="text-sm text-[var(--mo-danger)]">
                  暂时无法归档，请稍后重试。
                </p>
              ) : null}
              <DialogFooter>
                <DialogClose asChild>
                  <Button type="button" variant="outline">
                    取消
                  </Button>
                </DialogClose>
                <Button
                  type="button"
                  variant="destructive"
                  disabled={archiveConversation.isPending}
                  onClick={() => void confirmArchive()}
                >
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

export function ConversationSidebar() {
  const [cursor, setCursor] = useState<number | null>(null)
  const [cursorHistory, setCursorHistory] = useState<Array<number | null>>([])
  const conversations = useConversations({ limit: PAGE_SIZE, cursor })
  const parsedNextCursor = parseCursor(conversations.data?.next_cursor ?? null)
  const visitedCursors = new Set(cursorHistory)
  visitedCursors.add(cursor)
  const nextCursor =
    parsedNextCursor !== null &&
    parsedNextCursor > (cursor ?? -1) &&
    !visitedCursors.has(parsedNextCursor)
      ? parsedNextCursor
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
    <nav aria-label="Agent 会话" className="flex h-full min-h-0 min-w-0 flex-col">
      <div className="flex items-center justify-between gap-2 border-b border-[var(--mo-line)] pb-3">
        <div className="min-w-0">
          <p className="text-[0.65rem] font-semibold tracking-[0.18em] text-[var(--mo-blue)] uppercase">
            Conversations
          </p>
          <h2 className="truncate text-base font-semibold">研究会话</h2>
        </div>
        <Button asChild size="icon" variant="outline">
          <Link to={routePaths.agent.new()} aria-label="新建会话">
            <MessageSquarePlus aria-hidden="true" />
          </Link>
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto py-2">
        {conversations.isLoading ? <p role="status">正在加载会话…</p> : null}
        {conversations.isError ? (
          <div role="alert" className="space-y-2 py-4 text-sm">
            <p>会话列表暂时无法加载。</p>
            <Button type="button" size="sm" variant="outline" onClick={() => void conversations.refetch()}>
              重试
            </Button>
          </div>
        ) : null}
        {!conversations.isLoading && !conversations.isError && conversations.data?.items.length === 0 ? (
          <p className="py-6 text-sm text-[var(--mo-ink-muted)]">还没有会话，从一个研究问题开始。</p>
        ) : null}
        {conversations.data?.items.length ? (
          <ul className="min-w-0">
            {conversations.data.items.map((conversation) => (
              <ConversationRow key={conversation.id} conversation={conversation} />
            ))}
          </ul>
        ) : null}
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-[var(--mo-line)] pt-3">
        <Button
          type="button"
          size="sm"
          variant="ghost"
          disabled={cursorHistory.length === 0 || conversations.isFetching}
          onClick={goBack}
          aria-label="上一页"
        >
          <ChevronLeft aria-hidden="true" />
          上一页
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          disabled={nextCursor === null || conversations.isFetching}
          onClick={goForward}
          aria-label="下一页"
        >
          下一页
          <ChevronRight aria-hidden="true" />
        </Button>
      </div>
    </nav>
  )
}
