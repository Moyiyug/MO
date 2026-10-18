/** 流程图无节点时的空状态：十字准星线稿 + 一行等宽文字。 */
export function FlowEmptyState({ text = '0 个节点 · 等待计划生成' }: { text?: string }) {
  return (
    <div className="mo-op-empty" data-testid="flow-empty">
      <svg width="112" height="112" viewBox="0 0 112 112" fill="none" stroke="currentColor" strokeWidth="1" aria-hidden="true">
        <circle cx="56" cy="56" r="14" />
        <circle cx="56" cy="56" r="32" strokeDasharray="2 5" />
        <circle cx="56" cy="56" r="52" />
        <path d="M56 0v38M56 74v38M0 56h38M74 56h38" />
        <path d="M44 14l-9-9M80 94l9 9" strokeLinecap="square" />
      </svg>
      <p>{text}</p>
    </div>
  )
}
