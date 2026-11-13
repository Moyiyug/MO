import type { ReactNode } from 'react'

import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { BrandLoader } from '@/components/ui/loading'

import { agentCitations } from '../agentCitations'
import { safeAgentMarkdown } from '../toolPresentation'

export interface AssistantStreamProps {
  content: string
  renderMarkdown?: (content: string) => ReactNode
}

const decorateDraft = agentCitations([]).decorate

export function AssistantStream({ content, renderMarkdown }: AssistantStreamProps) {
  return (
    <div className="mo-agent-message-assistant mo-agent-message-stream">
      {renderMarkdown ? renderMarkdown(content) : (
        <SafeMarkdown
          markdown={safeAgentMarkdown(content, '回答包含无法安全展示的技术信息。')}
          className="mo-msg-prose"
          readable
          citationsPending
          decorate={decorateDraft}
        />
      )}
      <div className="m3-stream-status" role="status">
        <span aria-hidden="true"><BrandLoader size={22} label="" className="mo-thinking-mark" /></span>
        正在回复，引用待核对
      </div>
    </div>
  )
}
