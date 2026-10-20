import { SafeMarkdown } from '@/components/common/SafeMarkdown'

import { safeAgentMarkdown } from '../toolPresentation'

export interface AssistantStreamProps {
  content: string
}

/** Streaming answer (AUDIT §4.1): new blocks fade/rise in, a cobalt caret blinks at the end; no spinner. */
export function AssistantStream({ content }: AssistantStreamProps) {
  const markdown = safeAgentMarkdown(
    content,
    '回答包含无法安全展示的技术信息。',
  )
  return (
    <div
      role="status"
      aria-label="Agent 正在回复"
      className="mo-agent-message-assistant mo-agent-message-stream"
    >
      <SafeMarkdown markdown={markdown} className="mo-msg-prose mo-stream-prose" />
    </div>
  )
}
