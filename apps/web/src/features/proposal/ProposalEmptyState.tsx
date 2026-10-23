import { Compass } from 'lucide-react'

export function ProposalEmptyState({ seed, disabled, onSend }: { seed: string; disabled: boolean; onSend: (text: string) => void }) {
  const starters = [
    seed ? `我想做：${seed}。先帮我理清起点。` : '我有个模糊的研究想法，帮我从起点开始理清。',
    '我还不太了解这个领域，先带我扫一遍全景。',
    '我的时间和算力都很有限，帮我找一个能做完的方向。',
  ]
  return (
    <div className="mo-pr-empty-state">
      <span className="mo-pr-empty-icon" aria-hidden="true"><Compass /></span>
      <h2>开题：从想法到研究契约</h2>
      <p>五步：起点 → 全景 → 收敛 → 质询 → 契约。每一步 Agent 只问必要的问题，并给出推荐答案；不知道就用推荐值。</p>
      <div className="mo-pr-starters">
        {starters.map((s) => (
          <button key={s} type="button" disabled={disabled} onClick={() => onSend(s)}>{s}</button>
        ))}
      </div>
    </div>
  )
}
