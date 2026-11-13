import { useContext, useEffect } from 'react'
import { Navigate, useLocation, useParams } from 'react-router-dom'

import { MOError } from '@/api/client'
import { useConversation } from '@/api/conversations'
import { AgentConversationView } from '@/features/agent/AgentConversationView'

import { ConversationNavigationContext, conversationDestination, type ConversationDestination } from '../navigationContext'
import { routePaths } from '../routePaths'
import { RoutePendingPage } from './RoutePendingPage'

export function AgentConversationRoute() {
  return <ConversationRoute destination="notebook" />
}

export function ConversationRoute({ destination }: { destination: ConversationDestination }) {
  const { conversationId } = useParams()
  const location = useLocation()
  const validId = conversationId?.trim() ? conversationId : undefined
  const conversation = useConversation(validId, { refetchOnMount: 'always' })
  const resolveDestination = useContext(ConversationNavigationContext)
  const resolved = conversation.data ? conversationDestination(conversation.data.kind) : undefined
  const status = conversation.isError && conversation.error instanceof MOError ? conversation.error.status : undefined
  const routeError = status === 401 || status === 403 || status === 404
  useEffect(() => {
    if (resolved && !routeError) resolveDestination?.(location.key, resolved)
  }, [routeError, location.key, resolveDestination, resolved])
  if (!validId) throw new Response('Conversation not found', { status: 404 })
  if (routeError) throw new Response('Conversation unavailable', { status })
  if (!conversation.data && conversation.isError) return (
    <section className="m3-state m3-route-state" aria-labelledby="conversation-error-title">
      <div role="alert">
        <h1 id="conversation-error-title" className="m3-state-title">会话暂时无法加载</h1>
        <p className="m3-state-desc">请重试加载此会话。</p>
      </div>
      <button type="button" className="m3-btn m3-btn--outlined" disabled={conversation.isFetching} onClick={() => void conversation.refetch()}>
        重试
      </button>
    </section>
  )
  if (!conversation.data) return <RoutePendingPage />

  if (resolved && resolved !== destination) {
    const pathname = resolved === 'proposal' ? routePaths.proposal(validId) : routePaths.agent.conversation(validId)
    return <Navigate replace to={{ pathname, search: location.search, hash: location.hash }} state={location.state} />
  }

  return <AgentConversationView key={validId} conversationId={validId} destination={resolved} />
}
