import type { CompactStatus } from './useConversationMemoryLayer'

export function ConversationMemoryStatus({ state }: { state: CompactStatus }) {
  if (state.kind === 'idle') return null
  const text = state.kind === 'running' ? '正在压缩对话上下文…'
    : state.kind === 'done' ? '已压缩：较早的对话换成了摘要，点分隔线上的「查看摘要」可以展开。'
      : state.text
  return <p role="status" className="mo-thread-wrap mo-mem-status">{text}</p>
}
