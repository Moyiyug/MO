import { createContext, useCallback, useEffect, useState } from 'react'
import { useMatch } from 'react-router-dom'

import { routePaths } from './routePaths'

export type ConversationDestination = 'notebook' | 'proposal'

export function conversationDestination(kind: string | undefined): ConversationDestination {
  return kind === 'proposal' ? 'proposal' : 'notebook'
}

export const ConversationNavigationContext = createContext<((locationKey: string, destination: ConversationDestination) => void) | null>(null)

export function useNavigationContext(locationKey: string) {
  const [resolved, setResolved] = useState<{ locationKey: string; destination: ConversationDestination }>()
  const agent = useMatch('/agent/*')
  const agentDetail = useMatch('/agent/:conversationId')
  const proposals = useMatch('/proposals/*')
  const tasks = useMatch('/tasks/*')
  const repro = useMatch('/repro/*')
  const settings = useMatch('/settings/*')
  const conversationId = agentDetail?.params.conversationId
  const legacyDetail = Boolean(conversationId && conversationId !== 'new')
  const legacyDestination = resolved?.locationKey === locationKey ? resolved.destination : undefined

  const resolveDestination = useCallback((key: string, destination: ConversationDestination) => {
    setResolved((current) =>
      current?.locationKey === key && current.destination === destination ? current : { locationKey: key, destination })
  }, [])

  const context = { resolveDestination }
  if (proposals || (legacyDetail && legacyDestination === 'proposal')) {
    return {
      ...context,
      destination: 'proposal',
      create: { to: routePaths.newProposal(), label: '新建开题', inline: !proposals?.params['*'] },
    }
  }
  if (agent && (!legacyDetail || legacyDestination === 'notebook')) {
    return {
      ...context,
      destination: 'notebook',
      create: agent.params['*'] === 'new' ? undefined : { to: routePaths.agent.new(), label: '新建笔记本' },
    }
  }
  if (tasks) {
    return {
      ...context,
      destination: 'task',
      create: { to: routePaths.tasks.new(), label: '新建研究任务', inline: !tasks.params['*'] || tasks.params['*'] === 'new' },
    }
  }
  if (repro) {
    return {
      ...context,
      destination: 'repro',
      create: { to: routePaths.repro.new(), label: '新建复现', inline: !repro.params['*'] },
    }
  }
  return { ...context, destination: settings ? 'settings' : undefined, create: undefined }
}

export function useFocusNewEntry(hash: string, id: string | undefined) {
  useEffect(() => {
    if (!id || hash !== `#${id}`) return
    const target = document.getElementById(id)
    target?.focus()
  }, [hash, id])
}
