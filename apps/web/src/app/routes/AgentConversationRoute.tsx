import { useParams } from 'react-router-dom'

import { AgentConversationView } from '@/features/agent/AgentConversationView'

export function AgentConversationRoute() {
  const { conversationId } = useParams()
  if (!conversationId?.trim()) throw new Response('Conversation not found', { status: 404 })
  return <AgentConversationView conversationId={conversationId} />
}
