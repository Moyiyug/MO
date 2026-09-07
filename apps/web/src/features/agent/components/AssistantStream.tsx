import { LoaderCircle } from 'lucide-react'

import { SafeMarkdown } from '@/components/common/SafeMarkdown'

import { safeAgentMarkdown } from '../toolPresentation'

export interface AssistantStreamProps {
  content: string
}

export function AssistantStream({ content }: AssistantStreamProps) {
  const markdown = safeAgentMarkdown(
    content,
    '回答包含无法安全展示的技术信息。',
  )
  return (
    <div
      role="status"
      aria-label="Agent 正在回复"
      className="mo-agent-message-assistant mo-agent-message-stream motion-safe:animate-in motion-safe:fade-in motion-reduce:transition-none"
    >
      <div className="mo-agent-message-assistant-meta">
        <LoaderCircle
          aria-hidden="true"
          className="size-3.5 motion-safe:animate-spin motion-reduce:animate-none"
        />
        正在组织回答
      </div>
      <SafeMarkdown markdown={markdown} className="text-sm" />
    </div>
  )
}
