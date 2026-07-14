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
      className="min-w-0 rounded-r-xl rounded-bl-xl border border-blue-200/80 bg-blue-50/45 px-4 py-3 shadow-sm motion-safe:animate-in motion-safe:fade-in motion-reduce:transition-none"
    >
      <div className="mb-2 flex items-center gap-2 text-xs font-medium text-blue-700">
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
