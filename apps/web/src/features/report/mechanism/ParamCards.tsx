import type { ParamCard } from '@/types'

import { inlineCode } from './inlineCode'

/** Receiver / plumbing names carry no tuning meaning for a reader. */
const MEANINGLESS = new Set(['self', 'cls', 'this', 'args', 'kwargs', '*args', '**kwargs'])

export function isMeaningfulParam(name: string): boolean {
  return !MEANINGLESS.has(name.trim().replace(/^`|`$/g, ''))
}

export function ParamCards({ params }: { params: ParamCard[] }) {
  const shown = params.filter((param) => isMeaningfulParam(param.name))
  if (shown.length === 0) return null
  return <div className="mo-mech-params">
    {shown.map((param) => <article key={param.name} id={`mech-param-${param.name}`} className="mo-mech-param">
      <h3>{param.name.replace(/`/g, '')}</h3>
      <p>{inlineCode(param.meaning)}</p>
      <p className="mo-mech-param-effect"><strong className="mo-mech-label">↑ 调大</strong>{inlineCode(param.effect_up)}</p>
      <p className="mo-mech-param-effect"><strong className="mo-mech-label">↓ 调小</strong>{inlineCode(param.effect_down)}</p>
      {param.typical && <p className="mo-mech-param-effect"><strong className="mo-mech-label">典型值</strong>{inlineCode(param.typical)}</p>}
    </article>)}
  </div>
}
