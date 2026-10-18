import { cardText } from '@/lib/cardText'
import { CheckCircle2, Sparkles, XCircle } from 'lucide-react'

import type { RepoMechanism } from '@/types'

import { stepAnchor } from './mechanismModel'
import { inlineCode } from './inlineCode'

export function InsightCards({ repo }: { repo: RepoMechanism }) {
  const steps = repo.paths.flatMap((path) => path.steps)
  const highlights = repo.highlights.slice(0, 3)
  if (highlights.length === 0 && repo.misconceptions.length === 0) return null

  return <div className="mo-mech-insights">
    {highlights.map((highlight) => <article key={highlight.title} className="mo-mech-highlight">
      <h3><Sparkles aria-hidden="true" size={16} /> {inlineCode(highlight.title)}</h3>
      <p>{inlineCode(highlight.explanation)}</p>
      <p>{highlight.step_ids.map((stepId) => {
        const order = steps.find((step) => step.step_id === stepId)?.order
        return <a key={stepId} href={`#${stepAnchor(stepId)}`}>{order ? `见第 ${order} 步` : `见步骤 ${stepId}`}</a>
      })}</p>
    </article>)}
    {repo.misconceptions.map((item) => <article key={item.wrong} className="mo-mech-misconception">
      <div>
        <h3><XCircle aria-hidden="true" size={16} /> 常见误解</h3>
        <p>{cardText(item.wrong)}</p>
      </div>
      <div>
        <h3><CheckCircle2 aria-hidden="true" size={16} /> 实际上</h3>
        <p>{cardText(item.right)}</p>
      </div>
    </article>)}
  </div>
}
