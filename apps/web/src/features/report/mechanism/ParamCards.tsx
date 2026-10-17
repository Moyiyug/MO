import type { ParamCard } from '@/types'

import { inlineCode } from './inlineCode'
import { directionLabels, isMeaningfulParam } from './mechanismModel'

export function ParamCards({ params }: { params: ParamCard[] }) {
  const shown = params.filter((param) => isMeaningfulParam(param.name))
  if (shown.length === 0) return null
  return <div className="mo-mech-params">
    {shown.map((param) => <article key={param.name} id={`mech-param-${param.name}`} className="mo-mech-param">
      <h3>{param.name.replace(/`/g, '')}</h3>
      <p>{inlineCode(param.meaning)}</p>
      {directionLabels(param.typical) && <>
        <p className="mo-mech-param-effect"><strong className="mo-mech-label">{directionLabels(param.typical)?.[0]}</strong>{inlineCode(param.effect_up)}</p>
        <p className="mo-mech-param-effect"><strong className="mo-mech-label">{directionLabels(param.typical)?.[1]}</strong>{inlineCode(param.effect_down)}</p>
      </>}
      {!directionLabels(param.typical) && param.effect_up && <p className="mo-mech-param-effect"><strong className="mo-mech-label">影响</strong>{inlineCode(param.effect_up)}</p>}
      {param.typical && <p className="mo-mech-param-effect"><strong className="mo-mech-label">典型值</strong>{inlineCode(param.typical)}</p>}
    </article>)}
  </div>
}
