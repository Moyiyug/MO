import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Compass, Plus } from 'lucide-react'

import { useCreateProposal, useProposals } from '@/api/proposals'
import { notebookErrorText } from '@/api/notebooks'
import { routePaths } from '@/app/routePaths'
import { LoaderBlock } from '@/components/ui/loading'
import { Segmented } from '@/components/ui/segmented'
import type { ProposalDepth } from '@/types/proposal'

const STAGE_ZH = { intake: '起点', landscape: '全景', converge: '收敛', vet: '质询', contract: '契约' } as const

export function ProposalListView() {
  const list = useProposals()
  const create = useCreateProposal()
  const navigate = useNavigate()
  const [seed, setSeed] = useState('')
  const [depth, setDepth] = useState<ProposalDepth>('fast')
  const [error, setError] = useState<string | null>(null)
  const start = async () => {
    setError(null)
    try {
      const view = await create.mutateAsync({ seed: seed.trim(), depth })
      navigate(routePaths.agent.conversation(view.conversation_id))
    } catch (e) {
      setError(notebookErrorText(e, '没能创建开题，请重试。'))
    }
  }
  return (
    <div className="mo-pr-list">
      <header className="mo-pr-list-head">
        <h1><Compass aria-hidden="true" />开题</h1>
        <p>把一个模糊的想法，变成有依据的研究问题、研究契约和可执行的研究任务。</p>
      </header>
      <section className="mo-pr-new" aria-label="新建开题">
        <label htmlFor="proposal-seed">你想研究什么？一句话就行，可以很模糊</label>
        <textarea id="proposal-seed" rows={3} value={seed} placeholder="例如：想看看小模型能不能靠检索追上大模型的问答效果" onChange={(e) => setSeed(e.target.value)} />
        <div className="mo-pr-new-row">
          <Segmented ariaLabel="深度档位" size="sm" value={depth} onChange={(v) => setDepth(v as ProposalDepth)}
            options={[{ value: 'fast', label: '快速（约 8 轮）' }, { value: 'deep', label: '深入（约 16 轮）' }]} />
          <button type="button" className="ui-btn ui-btn--primary" disabled={create.isPending} onClick={() => void start()}>
            <Plus aria-hidden="true" />开始开题
          </button>
        </div>
        {error ? <p role="alert" className="mo-pr-error">{error}</p> : null}
      </section>
      <section aria-label="我的开题">
        <h2>我的开题</h2>
        {list.isLoading ? <LoaderBlock /> : !list.data?.length ? <p className="mo-pr-empty">还没有开题项目。</p> : (
          <ul className="mo-pr-list-items">
            {list.data.map((p) => (
              <li key={p.id}>
                <button type="button" onClick={() => navigate(routePaths.agent.conversation(p.conversation_id))}>
                  <strong>{p.title}</strong>
                  <span className="mo-pr-tag">{STAGE_ZH[p.stage]}</span>
                  <small>{p.direction ? `方向：${p.direction}` : p.seed || '未填写想法'}{p.task_count ? ` · 已派生 ${p.task_count} 个任务` : ''}</small>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
